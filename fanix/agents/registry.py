from .analyst import AnalystAgent
from .brief import BriefAgent
from .companion import CompanionAgent
from .desktop import DesktopAgent
from .network import NetworkAgent
from .reminder import ReminderAgent
from .research import ResearchAgent
from .system import SystemAgent
from .vision import VisionAgent
from .webwatch import WebWatchAgent


def all_agents():
    return [WebWatchAgent(), NetworkAgent(), VisionAgent(), ResearchAgent(), DesktopAgent(), AnalystAgent(),
            SystemAgent(), ReminderAgent(), BriefAgent(), CompanionAgent()]
