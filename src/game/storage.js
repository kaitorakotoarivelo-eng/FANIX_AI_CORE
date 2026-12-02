import { SAVE_VERSION, validateSave } from "./state.js";

const DB_NAME = "fanix-industry-empire";
const STORE_NAME = "saves";
const SAVE_KEY = "main";

function openDatabase() {
  return new Promise((resolve, reject) => {
    if (!("indexedDB" in globalThis)) return reject(new Error("IndexedDB indisponible"));
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE_NAME)) request.result.createObjectStore(STORE_NAME);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

export async function saveGame(state) {
  const payload = structuredClone({ ...state, version: SAVE_VERSION, paused: true });
  try {
    const db = await openDatabase();
    await new Promise((resolve, reject) => {
      const transaction = db.transaction(STORE_NAME, "readwrite");
      transaction.objectStore(STORE_NAME).put(payload, SAVE_KEY);
      transaction.oncomplete = resolve;
      transaction.onerror = () => reject(transaction.error);
    });
    db.close();
    return "indexedDB";
  } catch {
    localStorage.setItem("fanix-industry-empire-save", JSON.stringify(payload));
    return "localStorage";
  }
}

export async function loadGame() {
  let payload = null;
  try {
    const db = await openDatabase();
    payload = await new Promise((resolve, reject) => {
      const request = db.transaction(STORE_NAME, "readonly").objectStore(STORE_NAME).get(SAVE_KEY);
      request.onsuccess = () => resolve(request.result ?? null);
      request.onerror = () => reject(request.error);
    });
    db.close();
  } catch {
    payload = null;
  }
  if (!payload) {
    const raw = localStorage.getItem("fanix-industry-empire-save");
    payload = raw ? JSON.parse(raw) : null;
  }
  if (!validateSave(payload)) throw new Error("Aucune sauvegarde valide trouvée.");
  return payload;
}
