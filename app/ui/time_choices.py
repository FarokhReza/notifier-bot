"""Local-time pickers shared by reminders, habits, and tasks."""
import calendar
from datetime import date, datetime, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from app.i18n import tr


TIMES = (("morning", "09:00"), ("afternoon", "14:00"), ("evening", "20:00"))


def time_choices_kb(prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr(f"picker.{label}") + f" ({value})", callback_data=f"{prefix}:{value}")]
        for label, value in TIMES
    ] + [[InlineKeyboardButton(text=tr("picker.enter_time"), callback_data=f"{prefix}:manual")],
         [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")]])


def task_date_kb(prefix: str, now: datetime, *, due_at=None, year: int | None = None) -> InlineKeyboardMarkup:
    """Start with a compact 12-month grid for the selected year."""
    shown_year = year or now.year
    rows = [[InlineKeyboardButton(text=f"📅 {shown_year}", callback_data=f"{prefix}:noop")]]
    for first in (1, 4, 7, 10):
        row = []
        for month in range(first, first + 3):
            available = (shown_year, month) >= (now.year, now.month)
            row.append(InlineKeyboardButton(
                text=("" if available else "· ") + calendar.month_abbr[month],
                callback_data=(f"{prefix}:month:{shown_year}-{month:02d}" if available
                               else f"{prefix}:noop"),
            ))
        rows.append(row)
    navigation = []
    if shown_year > now.year:
        navigation.append(InlineKeyboardButton(text=tr("picker.previous_year"), callback_data=f"{prefix}:year:{shown_year-1}"))
    if shown_year < now.year + 10:
        navigation.append(InlineKeyboardButton(text=tr("picker.next_year"), callback_data=f"{prefix}:year:{shown_year+1}"))
    if navigation:
        rows.append(navigation)
    if due_at is not None:
        rows.append([InlineKeyboardButton(text=tr("picker.before_due"), callback_data=f"{prefix}:before")])
    if prefix.endswith(":due"):
        rows.append([InlineKeyboardButton(text=tr("picker.no_deadline"), callback_data="task_due:none")])
    rows += [
        [InlineKeyboardButton(text=tr("picker.enter_datetime"), callback_data=f"{prefix}:manual")],
        [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def task_day_kb(prefix: str, now: datetime, year: int, month: int) -> InlineKeyboardMarkup:
    """Seven-column calendar with dates before today disabled."""
    first = date(year, month, 1)
    previous = first - timedelta(days=1)
    following = (date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1))
    rows = [[InlineKeyboardButton(text=f"{calendar.month_name[month]} {year}", callback_data=f"{prefix}:noop")]]
    rows.append([InlineKeyboardButton(text=day, callback_data=f"{prefix}:noop")
                 for day in ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")])
    for week in calendar.monthcalendar(year, month):
        rows.append([
            InlineKeyboardButton(
                text=(str(day) if day and date(year, month, day) >= now.date() else "·"),
                callback_data=(f"{prefix}:date:{year}-{month:02d}-{day:02d}"
                               if day and date(year, month, day) >= now.date()
                               else f"{prefix}:noop"),
            ) for day in week
        ])
    navigation = []
    if (previous.year, previous.month) >= (now.year, now.month):
        navigation.append(InlineKeyboardButton(text="⬅️", callback_data=f"{prefix}:month:{previous:%Y-%m}"))
    navigation.append(InlineKeyboardButton(text=tr("picker.months"), callback_data=f"{prefix}:year:{year}"))
    if (following.year, following.month) <= (now.year + 10, 12):
        navigation.append(InlineKeyboardButton(text="➡️", callback_data=f"{prefix}:month:{following:%Y-%m}"))
    rows.append(navigation)
    rows.append([InlineKeyboardButton(text=tr("picker.enter_datetime"), callback_data=f"{prefix}:manual")])
    rows.append([InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
