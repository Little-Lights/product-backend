"""HTML for a carer opening a Lighthouse share link in a browser."""
from datetime import datetime
from html import escape
from typing import Any, Dict, Iterable, List, Optional


def wants_html(accept: Optional[str]) -> bool:
    value = (accept or "").lower()
    if "text/html" not in value:
        return False
    first = value.split(",")[0].strip()
    return not first.startswith("application/json")


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _e(value: Any) -> str:
    return escape(_text(value), quote=True)


def _items(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _initial(name: str) -> str:
    return (name[:1] or "L").upper()


def _when(value: Any) -> str:
    raw = _text(value)
    if not raw:
        return ""
    try:
        when = datetime.fromisoformat(raw)
    except ValueError:
        return ""
    hour = when.strftime("%I").lstrip("0") or "12"
    return f"{when.day} {when.strftime('%b')} · {hour}:{when.strftime('%M')} {when.strftime('%p')}"


def _chips(labels: Iterable[str]) -> str:
    items = [_e(label) for label in labels if _text(label)]
    if not items:
        return ""
    return '<div class="chips">' + "".join(f'<span class="chip">{item}</span>' for item in items) + "</div>"


def _rows(pairs: Iterable[tuple]) -> str:
    bits = []
    for title, detail in pairs:
        heading = _text(title)
        body = _text(detail)
        if not heading and not body:
            continue
        bits.append(
            f'<div class="row"><strong>{_e(heading)}</strong><span>{_e(body)}</span></div>'
            if body
            else f'<div class="row"><strong>{_e(heading)}</strong></div>'
        )
    return "".join(bits)


def _card(anchor: str, kicker: str, title: str, body: str, tone: str = "") -> str:
    if not body.strip():
        return ""
    klass = f"card {tone}".strip()
    return (
        f'<section class="{klass}" id="{escape(anchor, quote=True)}">'
        f'<p class="kicker">{_e(kicker)}</p><h2>{_e(title)}</h2>{body}</section>'
    )


def _nav(items: List[tuple]) -> str:
    if not items:
        return ""
    links = "".join(
        f'<a href="#{escape(anchor, quote=True)}">{_e(label)}</a>' for anchor, label in items
    )
    return f'<nav class="jumps">{links}</nav>'


def share_ended_html() -> str:
    return _shell(
        "This share link has ended",
        """
        <section class="card ended">
          <p class="kicker">Lighthouse</p>
          <h1>This share link has ended</h1>
          <p class="lede">For privacy, no child or family details are shown here.</p>
        </section>
        <p class="emergency">If this is an emergency, call 999 right away.</p>
        """,
    )


def share_limited_html() -> str:
    return _shell(
        "Please wait",
        """
        <section class="card ended">
          <p class="kicker">Lighthouse</p>
          <h1>Too many tries</h1>
          <p class="lede">Please wait a minute and try again.</p>
        </section>
        """,
    )


def share_page_html(payload: Dict[str, Any]) -> str:
    child = _dict(payload.get("child"))
    name = _text(child.get("first_name")) or "Child"
    age = child.get("age")
    recipient = _text(payload.get("recipient")) or "a carer"
    sections = _dict(payload.get("sections"))
    meta = []
    if isinstance(age, int):
        meta.append(f"Age {age}")
    meta.append(f"Shared with {recipient}")
    expires = _when(payload.get("expires_at"))
    if expires:
        meta.append(f"Until {expires}")
    cards = [
        ("medical", "Emergency", _medical(sections.get("medical"))),
        ("allergies", "Allergies", _allergies(sections.get("allergies"))),
        ("seizure", "Seizure", _seizure(sections.get("seizure"))),
        ("about", "About", _about(name, sections.get("about"))),
        ("talks", "Talks", _talks(name, sections.get("talks"))),
        ("food", "Food", _food(sections.get("food"))),
        ("calm", "Calm", _calm(sections.get("calm"))),
        ("daily", "Daily care", _daily(sections.get("daily"))),
        ("medicines", "Medicines", _medicines(sections.get("medicines"))),
    ]
    visible = [(anchor, label) for anchor, label, html in cards if html]
    body = f"""
      <header class="hero">
        <div class="mark">{_e(_initial(name))}</div>
        <div>
          <h1>{_e(name)}'s Lighthouse</h1>
          <p class="sub">{_e(" · ".join(meta))}</p>
        </div>
      </header>
      {_nav(visible)}
      {"".join(html for _anchor, _label, html in cards)}
      <p class="foot">Private notes, documents and journey are never included in this link.</p>
    """
    return _shell(f"{name}'s Lighthouse", body)


def _about(name: str, raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    loves = _chips(_text(_dict(item).get("label") or item) for item in _items(section.get("things_loved")))
    sensory = _rows(
        (_dict(item).get("title"), _dict(item).get("detail"))
        for item in _items(section.get("sensory_and_comfort"))
    )
    body = ""
    bio = _text(section.get("bio"))
    if bio:
        body += f'<p class="lede">{_e(bio)}</p>'
    if loves:
        body += f'<p class="label">Things loved</p>{loves}'
    body += sensory
    return _card("about", "About", f"About {name}", body)


def _talks(name: str, raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    talks = _rows(
        (_dict(item).get("title"), _dict(item).get("detail"))
        for item in _items(section.get("communication"))
    )
    phrases = _rows(
        (_dict(item).get("phrase"), _dict(item).get("meaning"))
        for item in _items(section.get("phrases"))
    )
    guidance = _text(section.get("talk_guidance"))
    body = talks
    if phrases:
        body += f'<p class="label">Phrases</p>{phrases}'
    if guidance:
        body += f'<p class="note">{_e(guidance)}</p>'
    return _card("talks", "How they talk", f"How {name} talks", body)


def _medical(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    allergies = []
    for item in _items(section.get("allergies")):
        row = _dict(item)
        name = _text(row.get("name"))
        if not name:
            continue
        severity = _text(row.get("severity"))
        note = _text(row.get("note"))
        allergies.append(
            '<div class="alert">'
            f'<span class="pill danger">{_e(name)}</span>'
            + (f'<span class="sev">{_e(severity)}</span>' if severity else "")
            + (f'<p>{_e(note)}</p>' if note else "")
            + "</div>"
        )
    steps = "".join(
        f'<li><span class="num">{index}</span><span>{_e(_dict(item).get("text") or item)}</span></li>'
        for index, item in enumerate(_items(section.get("emergency_steps")), start=1)
        if _text(_dict(item).get("text") or item)
    )
    steps_html = f'<ol class="steps">{steps}</ol>' if steps else ""
    gp = _dict(section.get("gp"))
    contacts = []
    if _text(gp.get("name")) or _text(gp.get("phone")):
        contacts.append(_call(_text(gp.get("name")) or "GP", gp.get("phone"), filled=True))
    for item in _items(section.get("emergency_contacts")):
        row = _dict(item)
        label = _text(row.get("name")) or "Contact"
        role = _text(row.get("role"))
        contacts.append(_call(f"{label} ({role})" if role else label, row.get("phone"), filled=not contacts))
    calls = f'<div class="calls">{"".join(contacts)}</div>' if contacts else ""
    return _card("medical", "Medical", "Medical & allergies", "".join(allergies) + steps_html + calls, "medical")


def _allergies(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    allergies = []
    for item in _items(section.get("allergies")):
        row = _dict(item)
        name = _text(row.get("name"))
        if not name:
            continue
        severity = _text(row.get("severity"))
        note = _text(row.get("note"))
        allergies.append(
            '<div class="alert">'
            f'<span class="pill danger">{_e(name)}</span>'
            + (f'<span class="sev">{_e(severity)}</span>' if severity else "")
            + (f'<p>{_e(note)}</p>' if note else "")
            + "</div>"
        )
    conditions = _rows(
        (_dict(item).get("name"), _dict(item).get("note"))
        for item in _items(section.get("conditions"))
    )
    body = "".join(allergies)
    if conditions:
        body += f'<p class="label">Conditions and notes</p>{conditions}'
    return _card("allergies", "Medical", "Allergies & conditions", body, "medical")


def _seizure(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    title = _text(section.get("banner_title"))
    banner = _text(section.get("banner_body"))
    looks = _chips(_text(item) for item in _items(section.get("looks_like")))
    steps = "".join(
        f'<li><span class="num">{index}</span><span><strong>{_e(_dict(item).get("title") or item)}</strong>'
        + (f'<br/>{_e(_dict(item).get("detail"))}' if _text(_dict(item).get("detail")) else "")
        + "</span></li>"
        for index, item in enumerate(_items(section.get("steps")), start=1)
        if _text(_dict(item).get("title") or item)
    )
    steps_html = f'<ol class="steps">{steps}</ol>' if steps else ""
    location = _text(section.get("medicine_location"))
    rescue = _dict(section.get("rescue_medicine"))
    contacts = []
    for item in _items(section.get("emergency_contacts")):
        row = _dict(item)
        label = _text(row.get("name")) or "Contact"
        role = _text(row.get("role"))
        contacts.append(_call(f"{label} ({role})" if role else label, row.get("phone"), filled=not contacts))
    body = ""
    if banner:
        body += f'<p class="lede">{_e(banner)}</p>'
    if looks:
        body += f'<p class="label">What it looks like</p>{looks}'
    body += steps_html
    if location:
        body += f'<p class="label">Medicine location</p><p class="note">{_e(location)}</p>'
    if _text(rescue.get("name")):
        bits = [bit for bit in (_text(rescue.get("name")), _text(rescue.get("dose"))) if bit]
        body += f'<p class="label">Rescue medicine</p><p class="note">{_e(" · ".join(bits))}</p>'
    if contacts:
        body += f'<div class="calls">{"".join(contacts)}</div>'
    heading = title or "Seizure plan"
    return _card("seizure", "Emergency", heading, body, "medical")


def _food(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    foods = _chips(
        " · ".join(part for part in (_text(_dict(item).get("name") or item), _text(_dict(item).get("note"))) if part)
        for item in _items(section.get("safe_foods"))
    )
    tips = _rows(("", _dict(item).get("text") or item) for item in _items(section.get("mealtime_tips")))
    allergies = []
    for item in _items(section.get("food_allergies")):
        row = _dict(item)
        name = _text(row.get("name"))
        if name:
            allergies.append(name)
    body = ""
    if foods:
        body += f'<p class="label">Safe foods</p>{foods}'
    if tips:
        body += f'<p class="label">Mealtime</p>{tips}'
    if allergies:
        body += '<p class="label">Food allergies</p>' + _chips(allergies)
    return _card("food", "Meals", "Food & meals", body)


def _calm(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    signs = _chips(_text(_dict(item).get("label") or item) for item in _items(section.get("signs")))
    helps = _rows(
        (_dict(item).get("title"), _dict(item).get("detail"))
        for item in _items(section.get("what_helps"))
    )
    saying = _chips(_text(_dict(item).get("phrase") or item) for item in _items(section.get("try_saying")))
    dont = _text(section.get("please_dont"))
    body = ""
    if signs:
        body += f'<p class="label">Signs</p>{signs}'
    if helps:
        body += f'<p class="label">What helps</p>{helps}'
    if saying:
        body += f'<p class="label">Try saying</p>{saying}'
    if dont:
        body += f'<div class="dont"><p class="label">Please don\'t</p><p>{_e(dont)}</p></div>'
    return _card("calm", "Calm", "Calm plan", body)


def _daily(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    rows = _rows(
        (_dict(item).get("title"), _dict(item).get("detail"))
        for item in _items(section.get("daily_care_and_aids"))
    )
    return _card("daily", "Routine", "Daily care", rows)


def _medicines(raw: Any) -> str:
    section = _dict(raw)
    if not section:
        return ""
    meds = []
    for item in _items(section.get("medicines")):
        row = _dict(item)
        name = _text(row.get("name"))
        if not name:
            continue
        bits = [bit for bit in (_text(row.get("dose")), _text(row.get("scheduled_time"))) if bit]
        meds.append(
            f'<div class="med"><strong>{_e(name)}</strong><span>{_e(" · ".join(bits))}</span></div>'
        )
    allergies = _chips(_text(_dict(item).get("name")) for item in _items(section.get("medicine_allergies")))
    body = "".join(meds)
    if allergies:
        body += f'<p class="label">Medicine allergies</p>{allergies}'
    return _card("medicines", "Medicines", "Medicines", body)


def _call(label: str, phone: Any, filled: bool = False) -> str:
    number = _text(phone)
    shown = _e(label)
    klass = "call filled" if filled else "call"
    if not number:
        return f'<span class="{klass}">{shown}</span>'
    href = "tel:" + "".join(ch for ch in number if ch.isdigit() or ch == "+")
    return f'<a class="{klass}" href="{escape(href, quote=True)}">{shown}<small>{_e(number)}</small></a>'


def _shell(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <meta name="robots" content="noindex,nofollow"/>
  <meta name="color-scheme" content="light"/>
  <title>{_e(title)}</title>
  <style>
    :root {{ color-scheme: light; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: #F5F2EC;
      color: #1B1815;
      font: 16px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    main {{ max-width: 430px; margin: 0 auto; padding: 20px 16px 48px; }}
    .brand {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }}
    .word {{ font-weight: 700; letter-spacing: -0.03em; }}
    .lock {{ height: 28px; padding: 0 10px; border-radius: 999px; background: #fff; border: 1px solid #E7E1D6; color: #736B60; font-size: 12px; font-weight: 700; display: inline-flex; align-items: center; }}
    .hero {{
      display: flex; gap: 14px; align-items: center;
      background: linear-gradient(135deg, #FDF1E7, #FCE7D8);
      border: 1px solid #E7E1D6; border-radius: 24px; padding: 18px;
    }}
    .mark {{
      width: 56px; height: 56px; border-radius: 28px; flex: 0 0 56px;
      background: #ECE8F5; color: #4E419C; display: flex; align-items: center; justify-content: center;
      font-size: 22px; font-weight: 700;
    }}
    .eyebrow, .kicker, .label {{ margin: 0 0 6px; font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; font-weight: 700; color: #736B60; }}
    h1 {{ margin: 0; font-size: 26px; line-height: 1.15; letter-spacing: -0.03em; }}
    h2 {{ margin: 0 0 12px; font-size: 18px; letter-spacing: -0.02em; }}
    .sub {{ margin: 6px 0 0; color: #5C554C; font-size: 14px; }}
    .jumps {{ display: flex; gap: 8px; overflow-x: auto; padding: 14px 0; scrollbar-width: none; }}
    .jumps::-webkit-scrollbar {{ display: none; }}
    .jumps a {{
      flex: 0 0 auto; height: 34px; padding: 0 14px; border-radius: 999px;
      background: #fff; border: 1px solid #E7E1D6; color: #1B1815; text-decoration: none;
      font-size: 13px; font-weight: 700; display: inline-flex; align-items: center;
    }}
    .card {{ background: #fff; border: 1px solid #E7E1D6; border-radius: 20px; padding: 16px; margin: 0 0 12px; }}
    .card.medical {{ background: #FDF1EE; }}
    .lede {{ margin: 0 0 12px; color: #5C554C; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .chip {{ min-height: 32px; padding: 6px 12px; border-radius: 999px; background: #F0ECE4; font-size: 14px; }}
    .pill.danger {{ background: #FBE5E0; color: #A3321F; }}
    .alert {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
    .alert p, .note, .dont p {{ margin: 8px 0 0; color: #5C554C; width: 100%; }}
    .sev {{ color: #A3321F; font-size: 13px; font-weight: 700; }}
    .row, .med {{ padding: 10px 0; border-top: 1px solid #E7E1D6; }}
    .row:first-of-type, .med:first-of-type {{ border-top: 0; padding-top: 0; }}
    .row strong, .med strong {{ display: block; }}
    .row span, .med span {{ color: #5C554C; font-size: 14px; }}
    .steps {{ list-style: none; margin: 12px 0 0; padding: 0; }}
    .steps li {{ display: flex; gap: 10px; align-items: flex-start; margin: 0 0 10px; }}
    .num {{ width: 24px; height: 24px; border-radius: 12px; background: #C2412D; color: #fff; font-size: 12px; font-weight: 700; display: flex; align-items: center; justify-content: center; flex: 0 0 24px; }}
    .calls {{ display: flex; flex-direction: column; gap: 8px; margin-top: 12px; }}
    .call {{
      min-height: 44px; border-radius: 999px; border: 1px solid #E7E1D6; background: #fff;
      color: #1B1815; text-decoration: none; font-weight: 700; display: flex; align-items: center; justify-content: center; gap: 8px; padding: 8px 14px;
    }}
    .call.filled {{ background: #2A6F4D; color: #fff; border-color: #2A6F4D; }}
    .call small {{ font-weight: 600; opacity: 0.8; }}
    .dont {{ margin-top: 12px; padding: 12px; border-radius: 16px; background: #FBE5E0; }}
    .dont .label {{ color: #A3321F; }}
    .foot {{ margin: 8px 4px 0; color: #736B60; font-size: 13px; }}
    .ended h1 {{ margin-bottom: 8px; }}
    .emergency {{ margin: 16px 0 0; background: #C2412D; color: #fff; border-radius: 999px; padding: 14px 16px; text-align: center; font-weight: 700; }}
  </style>
</head>
<body>
  <main>
    <div class="brand"><span class="word">Little Lights</span><span class="lock">View only</span></div>
    {body}
  </main>
</body>
</html>
"""
