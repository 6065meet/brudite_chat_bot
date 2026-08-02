"""Card (cardsV2) and dialog JSON builders for Chat event responses."""

from datetime import date

COMMON_TIMEZONES = [
    ("IST (Asia/Kolkata)", "Asia/Kolkata"),
    ("UTC", "UTC"),
    ("US Eastern (America/New_York)", "America/New_York"),
    ("US Pacific (America/Los_Angeles)", "America/Los_Angeles"),
    ("UK (Europe/London)", "Europe/London"),
    ("Central Europe (Europe/Berlin)", "Europe/Berlin"),
    ("Singapore (Asia/Singapore)", "Asia/Singapore"),
    ("Japan (Asia/Tokyo)", "Asia/Tokyo"),
    ("Australia (Australia/Sydney)", "Australia/Sydney"),
    ("Dubai (Asia/Dubai)", "Asia/Dubai"),
]


def _card(card_id: str, title: str, subtitle: str, sections: list[dict]) -> dict:
    return {
        "cardId": card_id,
        "card": {
            "header": {"title": title, "subtitle": subtitle},
            "sections": sections,
        },
    }


def option_picker_response() -> dict:
    """The two-option entry card: build a habit or log a reading summary."""
    card = _card(
        "option_picker",
        "Habit & Reading Bot",
        "What would you like to do?",
        [
            {
                "widgets": [
                    {
                        "buttonList": {
                            "buttons": [
                                {
                                    "text": "🌱 Build a habit",
                                    "onClick": {
                                        "action": {
                                            "function": "open_habit_onboarding",
                                            "interaction": "OPEN_DIALOG",
                                        }
                                    },
                                },
                                {
                                    "text": "📚 Log reading summary",
                                    "onClick": {
                                        "action": {
                                            "function": "open_reading_dialog",
                                            "interaction": "OPEN_DIALOG",
                                        }
                                    },
                                },
                            ]
                        }
                    }
                ]
            },
            {
                "widgets": [
                    {
                        "textParagraph": {
                            "text": (
                                "<b>Habits:</b> post your daily progress in this space "
                                "and @mention me — I'll count it and keep your streak alive.<br><br>"
                                "<b>Reading:</b> @mention me with the book, chapter, your summary "
                                "and how it connects with your life.<br><br>"
                                "Commands: /start · /habit · /reading · /stats"
                            )
                        }
                    }
                ]
            },
        ],
    )
    return {"cardsV2": [card]}


def _timezone_items() -> list[dict]:
    return [
        {"text": label, "value": value, "selected": i == 0}
        for i, (label, value) in enumerate(COMMON_TIMEZONES)
    ]


def _dialog_response(card: dict) -> dict:
    return {
        "actionResponse": {
            "type": "DIALOG",
            "dialogAction": {
                "dialog": {
                    "body": card["card"]
                }
            }
        }
    }


def habit_onboarding_dialog(as_dialog: bool = False) -> dict:
    card = _card(
        "habit_onboarding",
        "Build a reading habit",
        "Tell me your timezone and when you sleep.",
        [
            {
                "widgets": [
                    {
                        "selectionInput": {
                            "name": "timezone",
                            "label": "Your timezone",
                            "type": "DROPDOWN",
                            "items": _timezone_items(),
                        }
                    },
                    {
                        "textInput": {
                            "name": "sleep_time",
                            "label": "Sleep time (24h, e.g. 23:30)",
                            "hintText": "I DM you before this if you haven't logged today",
                            "type": "SINGLE_LINE",
                        }
                    },
                ]
            },
            {
                "widgets": [
                    {
                        "buttonList": {
                            "buttons": [
                                {
                                    "text": "Start reading habit",
                                    "onClick": {
                                        "action": {
                                            "function": "submit_habit_onboarding",
                                        }
                                    },
                                }
                            ]
                        }
                    }
                ]
            },
        ],
    )
    if as_dialog:
        return _dialog_response(card)
    return {"cardsV2": [card]}


def reading_dialog(as_dialog: bool = False) -> dict:
    card = _card(
        "reading_log",
        "Log reading summary",
        "What did you read today?",
        [
            {
                "widgets": [
                    {
                        "textInput": {
                            "name": "book_title",
                            "label": "Book",
                            "hintText": "e.g. Deep Work",
                            "type": "SINGLE_LINE",
                        }
                    },
                    {
                        "textInput": {
                            "name": "chapter",
                            "label": "Chapter / pages",
                            "hintText": "e.g. Chapter 4",
                            "type": "SINGLE_LINE",
                        }
                    },
                    {
                        "textInput": {
                            "name": "summary",
                            "label": "Summary (in your own words)",
                            "type": "MULTIPLE_LINE",
                        }
                    },
                ]
            },
            {
                "widgets": [
                    {
                        "buttonList": {
                            "buttons": [
                                {
                                    "text": "Log it",
                                    "onClick": {
                                        "action": {
                                            "function": "submit_reading_log",
                                        }
                                    },
                                }
                            ]
                        }
                    }
                ]
            },
        ],
    )
    if as_dialog:
        return _dialog_response(card)
    return {"cardsV2": [card]}


def close_dialog_response(notification: str) -> dict:
    return {
        "action": {
            "navigations": [{"endNavigation": {"action": "CLOSE_DIALOG"}}],
            "notification": {"text": notification},
        }
    }


def stats_card_response(lines: list[str], subtitle: str | None = None) -> dict:
    sub = subtitle or "Reading stats"
    widgets = [{"textParagraph": {"text": line}} for line in lines] or [
        {"textParagraph": {"text": "Nothing logged yet — start with /start!"}}
    ]
    card = _card("stats", "Stats", sub, [{"widgets": widgets}])
    return {"cardsV2": [card]}


def _period_days_label(start: date | None, end: date | None) -> str:
    if start and end:
        if start == end:
            return start.strftime("%a %d %b")
        return f"{start.strftime('%d %b')} – {end.strftime('%d %b')}"
    return "All time"


def user_stats_card(data: dict) -> dict:
    """Render a personal reading status sheet."""
    widgets: list[dict] = []
    widgets.append(
        {
            "textParagraph": {
                "text": f"<b>📚 Your Reading Status — {data['period_label']}</b>"
            }
        }
    )
    widgets.append(
        {"textParagraph": {"text": f"<i>{_period_days_label(data['start'], data['end'])}</i>"}}
    )

    period_days = (
        (data["end"] - data["start"]).days + 1 if data["start"] and data["end"] else 0
    )
    period_days = period_days or data["days_logged"] or 1
    summary = (
        f"👤 <b>{data['name']}</b> · "
        f"{data['days_logged']}/{period_days} days · "
        f"{data['total_logs']} log(s) · "
        f"🔥 streak {data['current_streak']} (best {data['longest_streak']})"
    )
    widgets.append({"textParagraph": {"text": summary}})

    if data["grid"]:
        widgets.append({"textParagraph": {"text": "<b>Day-by-day</b>"}})
        for line in data["grid"]:
            widgets.append({"textParagraph": {"text": line}})
    else:
        widgets.append(
            {"textParagraph": {"text": "No reading logs in this period yet."}}
        )

    widgets.append(
        {
            "textParagraph": {
                "text": f"<b>Missed:</b> {data['missed_dates']}"
            }
        }
    )

    if data["books"]:
        widgets.append(
            {"textParagraph": {"text": f"📖 Books: {', '.join(data['books'])}"}}
        )

    card = _card(
        "user_stats",
        "Your Reading Stats",
        data["period_label"],
        [{"widgets": widgets}],
    )
    return {"cardsV2": [card]}


def stats_period_card() -> dict:
    """Card for selecting a time period for reading stats."""
    body = _card(
        "stats_period",
        "📊 Reading Stats",
        "Choose a time period",
        [
            {
                "widgets": [
                    {
                        "buttonList": {
                            "buttons": [
                                {
                                    "text": "📅 Today",
                                    "onClick": {
                                        "action": {
                                            "function": "stats_day",
                                        }
                                    },
                                },
                                {
                                    "text": "📅 This Week",
                                    "onClick": {
                                        "action": {
                                            "function": "stats_week",
                                        }
                                    },
                                },
                                {
                                    "text": "📅 This Month",
                                    "onClick": {
                                        "action": {
                                            "function": "stats_month",
                                        }
                                    },
                                },
                            ]
                        }
                    }
                ]
            },
        ],
    )
    return {"cardsV2": [body]}


def admin_stats_card(data: dict) -> dict:
    """Render admin reading stats as a visually structured two-section card."""
    widgets: list[dict] = []

    # ── Header ──────────────────────────────────────────────────────────────
    widgets.append(
        {
            "textParagraph": {
                "text": f"<b>📊 Admin Reading Stats — {data['period_label']}</b>"
            }
        }
    )
    widgets.append(
        {"textParagraph": {"text": f"<i>{_period_days_label(data['start'], data['end'])}</i>"}}
    )

    period_days = (
        (data["end"] - data["start"]).days + 1 if data["start"] and data["end"] else 0
    )
    period_days = period_days or 1

    # ── Section 1: Logged ───────────────────────────────────────────────────
    logged = data.get("logged", [])
    not_logged = data.get("not_logged", [])

    if logged:
        widgets.append(
            {"textParagraph": {"text": f"<b>✅ Logged ({len(logged)})</b>"}}
        )
        for r in logged:
            summary = (
                f"👤 <b>{r['name']}</b> · "
                f"{r['days_logged']}/{period_days} days · "
                f"{r['total_logs']} log(s) · "
                f"🔥 streak {r['current_streak']} (best {r['longest_streak']})"
            )
            widgets.append({"textParagraph": {"text": summary}})
            if r["grid"]:
                for line in r["grid"]:
                    widgets.append({"textParagraph": {"text": line}})
            missed_str = r.get("missed_dates", "None")
            missed_count = r.get("missed_count", 0)
            if missed_count:
                widgets.append(
                    {
                        "textParagraph": {
                            "text": f"<b>Missed ({missed_count}):</b> {missed_str}"
                        }
                    }
                )
            if r.get("books"):
                widgets.append(
                    {"textParagraph": {"text": f"📖 Books: {', '.join(r['books'])}"}}
                )
            widgets.append({"textParagraph": {"text": ""}})
    else:
        widgets.append(
            {"textParagraph": {"text": "✅ <i>No one has logged in this period yet.</i>"}}
        )

    # ── Section 2: Not Yet Logged ───────────────────────────────────────────
    if not_logged:
        widgets.append(
            {"textParagraph": {"text": f"<b>❌ Not Yet Logged ({len(not_logged)})</b>"}}
        )
        for m in not_logged:
            widgets.append(
                {"textParagraph": {"text": f"👤 {m['name']}"}}
            )
        widgets.append({"textParagraph": {"text": ""}})

    # ── Footer ──────────────────────────────────────────────────────────────
    if logged:
        top_name = data.get("top_streak_user", "")
        top_val = data.get("top_streak_val", 0)
        widgets.append(
            {
                "textParagraph": {
                    "text": (
                        f"🏆 <b>Top streak</b>: {top_name} "
                        f"({top_val} days) · "
                        f"{data['member_count']} member(s)"
                    )
                }
            }
        )
    else:
        widgets.append(
            {
                "textParagraph": {
                    "text": f"📊 {data['member_count']} member(s) · No logs yet."
                }
            }
        )

    card = _card(
        "admin_stats",
        "Reading Stats",
        data["period_label"],
        [{"widgets": widgets}],
    )
    return {"cardsV2": [card]}

