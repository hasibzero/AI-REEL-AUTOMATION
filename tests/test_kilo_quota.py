"""Kilo quota persistence: record / disable / toggle / reset / limit."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "H:/AI REEL")

from src.db.repository import TopicRepository

failures = []


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        failures.append(name)


tmp = Path("C:/Users/hasib/AppData/Local/Temp/opencode/qkilo.db")
if tmp.exists():
    tmp.unlink()
repo = TopicRepository(str(tmp))

q = repo.get_llm_quota()
check("kilo block present",
      q["kilo"] == {"requests": 0, "tokens": 0, "enabled": True,
                    "disabled_reason": None})
check("kilo enabled initially", repo.is_kilo_enabled() is True)

repo.record_kilo_use(35)
repo.record_kilo_use(7)
q = repo.get_llm_quota()
check("kilo usage counted",
      q["kilo"]["requests"] == 2 and q["kilo"]["tokens"] == 42)

repo.disable_kilo_today("401 test")
check("kilo disabled", repo.is_kilo_enabled() is False)
check("disable reason kept",
      repo.get_llm_quota()["kilo"]["disabled_reason"] == "401 test")

repo.set_kilo_enabled_today(True)
check("manual re-enable", repo.is_kilo_enabled() is True)

repo.set_setting("gemini_daily_request_limit", "99")
check("limit override read",
      repo.get_llm_quota()["daily_limit"] == 99)

repo.reset_llm_quota_today()
q = repo.get_llm_quota()
check("reset clears kilo too",
      q["kilo"] == {"requests": 0, "tokens": 0, "enabled": True,
                    "disabled_reason": None}
      and q["gemini_requests"] == 0)
check("reset keeps limit override", q["daily_limit"] == 99)

print()
if failures:
    print("FAILURES:", failures)
    sys.exit(1)
print("ALL KILO QUOTA DB CHECKS PASSED")
