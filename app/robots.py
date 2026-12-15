"""Minimal robots.txt support with * and $ wildcards (the stdlib parser has neither)."""

import re
from dataclasses import dataclass, field


@dataclass
class RobotsRules:
    rules: list[tuple[bool, str]] = field(default_factory=list)  # (allow, pattern)
    crawl_delay: float | None = None

    def can_fetch(self, path: str) -> bool:
        """The longest matching pattern wins; on a tie, Allow wins."""
        best: tuple[int, bool] | None = None
        for allow, pattern in self.rules:
            if pattern and _matches(pattern, path):
                key = (len(pattern), allow)
                if best is None or key > best:
                    best = key
        return True if best is None else best[1]


ALLOW_ALL = RobotsRules()
DISALLOW_ALL = RobotsRules(rules=[(False, "/")])


def _matches(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.match(regex + ("$" if anchored else ""), path) is not None


def parse_robots(text: str, agent_token: str) -> RobotsRules:
    """Use the group naming our agent token if there is one, otherwise the '*' group."""
    groups: list[tuple[list[str], list[tuple[bool, str]], list[float]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    delays: list[float] = []
    last_was_agent = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if not last_was_agent and agents:
                groups.append((agents, rules, delays))
                agents, rules, delays = [], [], []
            agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if not agents:
            continue
        if key in ("allow", "disallow"):
            rules.append((key == "allow", value))
        elif key == "crawl-delay":
            try:
                delays.append(float(value))
            except ValueError:
                pass
    if agents:
        groups.append((agents, rules, delays))

    token = agent_token.lower()
    chosen = [g for g in groups if token in g[0]] or [g for g in groups if "*" in g[0]]
    result = RobotsRules()
    for _, group_rules, group_delays in chosen:
        result.rules.extend(group_rules)
        if group_delays:
            result.crawl_delay = max(group_delays + [result.crawl_delay or 0])
    return result
