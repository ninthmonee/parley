"""Use cases called by the HTTP layer that need a database transaction.

Routes never open connections themselves. Each function here owns exactly one
transaction (``with connect()``), loads the account settings it needs, and
delegates to the domain modules, whose functions take an open ``db`` so they
can be composed inside a single transaction.
"""
from parley.core.settings import load_config
from parley.db.connection import connect

from . import catalog, grammar, review, series, stats, usage


# Conversations

def conversation_detail(conversation_id):
    with connect() as db:
        conv = catalog.get_conversation(db, conversation_id)
        conv['speech'] = stats.conversation_speech(db, conversation_id)
        return conv


def start_conversation(scenario_id, difficulty=None):
    with connect() as db:
        return catalog.start_conversation(db, scenario_id, difficulty)


# Review queue and notebook

def review_queue(kind='all'):
    cfg = load_config()
    with connect() as db:
        return catalog.review_page(db, kind or 'all', cfg)


def review_calibration():
    target = review.target_retention(load_config())
    with connect() as db:
        return review.calibration(db, target)


def notebook_items(limit=50, offset=0, q='', kind='', entry_type=''):
    with connect() as db:
        return catalog.items_page(db, limit=limit, offset=offset, q=q,
                                  kind=kind, entry_type=entry_type)


def create_item(data):
    with connect() as db:
        return review.create_item(db, data)


def rate_item(item_id, result):
    target = review.target_retention(load_config())
    with connect() as db:
        return review.rate_item(db, item_id, result, target)


def dedupe_items():
    with connect() as db:
        return review.dedupe_items(db)


def enrich_item(item_id):
    cfg = load_config()
    with connect() as db:
        return review.enrich_item(db, item_id, cfg)


def dispute_item(item_id, reason=''):
    with connect() as db:
        return review.dispute_item(db, item_id, reason)


def update_item(item_id, data):
    with connect() as db:
        return review.update_item(db, item_id, data)


# Grammar

def grammar_overview():
    with connect() as db:
        return catalog.grammar_overview(db)


def grammar_session(session_id):
    with connect() as db:
        return grammar.grammar_session(db, session_id)


def grammar_topic(topic):
    with connect() as db:
        return catalog.topic_detail(db, topic)


# Series and challenges

def series_index():
    with connect() as db:
        return catalog.series_index(db)


def series_detail(series_id):
    with connect() as db:
        return series.series_row(db, series_id)


def challenges():
    with connect() as db:
        return catalog.challenges_page(db)


# History, progress and usage

def history():
    with connect() as db:
        return catalog.history_page(db)


def progress():
    with connect() as db:
        return catalog.stats_page(db)


def calendar(month=None):
    with connect() as db:
        return catalog.calendar_page(db, month)


def usage_summary(days=30):
    cfg = load_config()
    with connect() as db:
        return usage.usage_summary(db, days, cfg)
