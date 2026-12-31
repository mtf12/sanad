# Usage limits: per minute in the memory of the server, per day in the store.

import math
import time
from datetime import datetime, timedelta, timezone
from api.auth import hash_token

# The message of every limit.
LIMIT_MESSAGES = {
    "session_minute": {"ar": "أرسلت أسئلة كثيرة خلال دقيقة واحدة. مدة الانتظار بالثواني: {seconds}.",
                       "en": "Too many questions in one minute. Try again in {seconds} seconds."},
    "ip_minute": {"ar": "وصلت أسئلة كثيرة من شبكتك خلال دقيقة واحدة. مدة الانتظار بالثواني: {seconds}.",
                  "en": "Too many questions from your network in one minute. Try again in {seconds} seconds."},
    "ip_day": {"ar": "بلغت شبكتك حدها اليومي من الأسئلة. حاول مرة أخرى غدًا.",
               "en": "Your network reached its daily number of questions. Try again tomorrow."},
    "day_all": {"ar": "بلغ سند حده اليومي من الأسئلة. حاول مرة أخرى غدًا.",
                "en": "Sanad reached its daily number of questions. Try again tomorrow."},
    "big_requests": {"ar": "بلغت الحد اليومي لطلبات المقارنة والتقارير. حاول مرة أخرى غدًا.",
                     "en": "You reached the daily number of comparisons and reports. Try again tomorrow."},
    "busy": {"ar": "سند مشغول بأسئلة أخرى. مدة الانتظار بالثواني: {seconds}.",
             "en": "Sanad is busy with other questions. Try again in {seconds} seconds."},
}


# A usage limit that is used up.
class LimitReached(Exception):
    # Keep the name of the limit and the seconds to wait.
    def __init__(self, limit_name: str, retry_after: int):
        super().__init__(limit_name)
        self.limit_name, self.retry_after = limit_name, retry_after


# Describe a reached limit for the user.
def describe_limit(limit: LimitReached, language: str) -> dict:
    message = LIMIT_MESSAGES[limit.limit_name][language].format(seconds=limit.retry_after)
    return {"error": "limit", "limit": limit.limit_name, "message": message,
            "retry_after_seconds": limit.retry_after}


# Give today in UTC and the seconds until the next day starts.
def read_day() -> tuple:
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return now.date(), math.ceil((tomorrow - now).total_seconds())


# Forget the questions older than one minute, and the askers with none left.
def drop_old_times(minute_counts: dict, now: float) -> None:
    for key in list(minute_counts):
        minute_counts[key] = [moment for moment in minute_counts[key] if now - moment < 60]
        if not minute_counts[key]:
            del minute_counts[key]


# Stop when this asker already has the allowed number of questions in the last minute.
def check_minute_limit(minute_counts: dict, key: tuple, allowed: int, limit_name: str, now: float) -> None:
    times = minute_counts.get(key, [])
    if len(times) >= allowed:
        raise LimitReached(limit_name, max(1, math.ceil(60 - (now - times[0]))))


# Stop when the daily limit of everyone or of this IP address is used up.
def check_daily_limits(usage: dict, settings, seconds_left: int) -> None:
    if usage["all_questions"] >= settings.daily_question_limit:
        raise LimitReached("day_all", seconds_left)
    ip_allowed = max(1, int(settings.daily_question_limit * settings.ip_daily_share))
    if usage["ip_questions"] >= ip_allowed:
        raise LimitReached("ip_day", seconds_left)


# Check every limit known before answering, count the question, and give what is needed to return it.
def admit_question(state, token: str, user_id: str | None, ip_hash: str) -> dict:
    settings, token_hash = state.settings, hash_token(token)
    session_key, ip_key = ("session", token_hash), ("ip", ip_hash)
    with state.limit_lock:
        now = time.monotonic()
        day, seconds_left = read_day()
        drop_old_times(state.minute_counts, now)
        check_minute_limit(state.minute_counts, session_key, settings.session_questions_per_minute,
                           "session_minute", now)
        check_minute_limit(state.minute_counts, ip_key, settings.ip_questions_per_minute, "ip_minute", now)
        check_daily_limits(state.db.read_daily_usage(state.store, day, user_id, ip_hash), settings, seconds_left)
        for key in (session_key, ip_key):
            state.minute_counts.setdefault(key, []).append(now)
        user_id = user_id or state.db.find_or_create_user(state.store, token_hash)
        state.db.add_daily_usage(state.store, day, user_id, ip_hash, questions=1)
    return {"user_id": user_id, "ip_hash": ip_hash, "day": day, "moment": now, "minute_keys": (session_key, ip_key)}


# Uncount one question that never started, on the day it was counted, and leave every other question.
def return_question(state, admitted: dict) -> None:
    with state.limit_lock:
        for key in admitted["minute_keys"]:
            times = state.minute_counts.get(key, [])
            if admitted["moment"] in times:
                times.remove(admitted["moment"])
        state.db.add_daily_usage(state.store, admitted["day"], admitted["user_id"], admitted["ip_hash"], questions=-1)


# Count a big request once its type is known, or stop when the session used its number for today.
def count_big_request(state, user_id: str, ip_hash: str) -> None:
    with state.limit_lock:
        day, seconds_left = read_day()
        usage = state.db.read_daily_usage(state.store, day, user_id, ip_hash)
        if usage["session_big_requests"] >= state.settings.session_big_requests_per_day:
            raise LimitReached("big_requests", seconds_left)
        state.db.add_daily_usage(state.store, day, user_id, ip_hash, big_requests=1)
