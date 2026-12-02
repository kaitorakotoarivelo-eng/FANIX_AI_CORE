"""FANIX NETWORK : surveille la connexion Internet (coupures, latence, DNS) et les appareils du réseau local."""
import ipaddress
import os
import re
import socket
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from .base import Agent, AgentResult, Context, Event, Field
from .permissions import Permission

ARP_RE = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})")


def fmt_duration(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min"


def parse_arp(output: str, subnet: Optional[ipaddress.IPv4Network] = None) -> dict[str, str]:
    """{mac: ip} des appareils vus (hors diffusion/multicast)."""
    found: dict[str, str] = {}
    for ip, mac in ARP_RE.findall(output):
        mac = mac.lower().replace("-", ":")
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if mac in ("ff:ff:ff:ff:ff:ff",) or mac.startswith("01:00:5e") or addr.is_multicast:
            continue
        if subnet and (addr not in subnet or addr == subnet.broadcast_address):
            continue
        found[mac] = ip
    return found


def tcp_probe(host: str, port: int, timeout: float = 2.0) -> Optional[float]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.perf_counter() - t0) * 1000
    except OSError:
        return None


def dns_probe(name: str) -> Optional[float]:
    t0 = time.perf_counter()
    try:
        socket.getaddrinfo(name, 80)
        return (time.perf_counter() - t0) * 1000
    except OSError:
        return None


def local_subnet() -> Optional[ipaddress.IPv4Network]:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        return ipaddress.ip_network(ip + "/24", strict=False)
    except OSError:
        return None


def _ping(ip: str) -> None:
    cmd = ["ping", "-n", "1", "-w", "300", ip] if os.name == "nt" else ["ping", "-c", "1", "-W", "1", ip]
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        subprocess.run(cmd, capture_output=True, timeout=3, **kw)
    except (OSError, subprocess.TimeoutExpired):
        pass


def lan_scan() -> dict[str, str]:
    net = local_subnet()
    if not net:
        return {}
    with ThreadPoolExecutor(max_workers=32) as ex:
        list(ex.map(_ping, [str(h) for h in net.hosts()]))
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        out = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=10, **kw).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_arp(out, net)


class NetworkAgent(Agent):
    id = "network"
    name = "FANIX NETWORK"
    icon = "📡"
    description = ("Surveille ta connexion : coupures et durée, latence, DNS, et nouveaux appareils sur ton réseau. "
                   "Utile pour diagnostiquer une connexion instable.")
    required_permissions = (Permission.NETWORK,)
    default_interval_s = 30
    min_interval_s = 10
    fields = [
        Field("targets", "Cibles de test (hôte:port, une par ligne)", "multiline",
              "1.1.1.1:53\n8.8.8.8:53\n9.9.9.9:53", required=True),
        Field("dns_name", "Nom de domaine à résoudre", "text", "example.com"),
        Field("latency_warn_ms", "Alerte si latence supérieure à (ms)", "int", 300, min=20, max=10000),
        Field("fail_threshold", "Coupure confirmée après N échecs consécutifs", "int", 3, min=1, max=20),
        Field("scan_lan", "Détecter les nouveaux appareils du réseau local", "bool", True),
        Field("scan_every_min", "Fréquence du scan du réseau (minutes)", "int", 10, min=2, max=1440),
    ]

    def validate(self, params):
        errors = super().validate(params)
        for ln in str(params.get("targets", "")).splitlines():
            if ln.strip() and not re.match(r"^[\w.\-]+:\d{1,5}$", ln.strip()):
                errors.append(f"Cible invalide (format hôte:port) : {ln.strip()}")
        return errors

    # séparés pour pouvoir être remplacés dans les tests
    def probe(self, targets: list[tuple[str, int]]) -> list[Optional[float]]:
        with ThreadPoolExecutor(max_workers=max(1, len(targets))) as ex:
            return list(ex.map(lambda t: tcp_probe(t[0], t[1]), targets))

    def dns(self, name: str) -> Optional[float]:
        return dns_probe(name)

    def scan(self) -> dict[str, str]:
        return lan_scan()

    def run(self, mission: dict, ctx: Context) -> AgentResult:
        p, st = mission["params"], dict(mission["state"] or {})
        now = time.time()
        targets = []
        for ln in str(p.get("targets", "")).splitlines():
            if ln.strip():
                host, port = ln.strip().rsplit(":", 1)
                targets.append((host, int(port)))
        warn = int(p.get("latency_warn_ms") or 300)
        threshold = int(p.get("fail_threshold") or 3)
        res = self.probe(targets)
        oks = [r for r in res if r is not None]
        online = bool(oks)
        lat = statistics.median(oks) if oks else None
        dns_ms = self.dns(str(p["dns_name"])) if online and str(p.get("dns_name", "")).strip() else None
        events: list[Event] = []

        st["checks"] = st.get("checks", 0) + 1
        st["ok"] = st.get("ok", 0) + (1 if online else 0)
        if online:
            if st.get("down_since"):
                dur = now - st["down_since"]
                events.append(Event("Connexion rétablie", f"Coupure de {fmt_duration(dur)}.", "alerte",
                                    {"start": st["down_since"], "end": now, "duration": dur}))
                st["down_since"] = None
            st["fails"] = 0
            st.pop("first_fail", None)
            if str(p.get("dns_name", "")).strip():
                if dns_ms is None and not st.get("dns_bad"):
                    st["dns_bad"] = True
                    events.append(Event("DNS défaillant", "Internet répond mais la résolution de noms échoue.", "alerte"))
                elif dns_ms is not None and st.get("dns_bad"):
                    st["dns_bad"] = False
                    events.append(Event("DNS rétabli", "", "info"))
            if lat is not None and lat > warn:
                st["high"] = st.get("high", 0) + 1
                if st["high"] >= 3 and not st.get("high_alerted"):
                    st["high_alerted"] = True
                    events.append(Event("Latence élevée", f"{lat:.0f} ms (seuil {warn} ms) de façon répétée.", "alerte"))
            else:
                if st.get("high_alerted"):
                    events.append(Event("Latence normale", f"{lat:.0f} ms.", "info"))
                st["high"], st["high_alerted"] = 0, False
        else:
            st["fails"] = st.get("fails", 0) + 1
            st.setdefault("first_fail", now)
            if st["fails"] >= threshold and not st.get("down_since"):
                st["down_since"] = st["first_fail"]
                events.append(Event("Internet coupé", f"Aucune cible ne répond depuis {fmt_duration(now - st['first_fail'])}.",
                                    "alerte", {"start": st["first_fail"]}))
        hist = st.get("hist", [])
        hist.append([int(now), round(lat) if lat is not None else None])
        st["hist"] = hist[-60:]

        if p.get("scan_lan", True) and now - st.get("last_scan", 0) >= int(p.get("scan_every_min") or 10) * 60 \
                and not ctx.stop.is_set():
            devices = self.scan()
            st["last_scan"] = now
            known = st.get("devices")
            if devices:
                if known is None:
                    known = {}
                    st["baseline"] = True
                    events.append(Event("Réseau local analysé", f"{len(devices)} appareil(s) détecté(s) et mémorisé(s).",
                                        "info"))
                else:
                    for mac, ip in devices.items():
                        if mac not in known:
                            events.append(Event("Nouvel appareil sur le réseau", f"Adresse {ip} — MAC {mac}", "alerte",
                                                {"mac": mac, "ip": ip}))
                for mac, ip in devices.items():
                    known[mac] = {"ip": ip, "last": int(now)}
                st["devices"] = dict(list(known.items())[-200:])
                st["online_devices"] = len(devices)

        uptime = 100 * st["ok"] / st["checks"]
        if online:
            summary = f"En ligne · {lat:.0f} ms · disponibilité {uptime:.1f} %"
        else:
            summary = f"HORS LIGNE ({st['fails']} échec(s)) · disponibilité {uptime:.1f} %"
        if st.get("online_devices"):
            summary += f" · {st['online_devices']} appareils"
        return AgentResult(summary, events, st)
