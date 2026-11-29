"""Conversation states shared by handlers and form workflows."""

from aiogram.fsm.state import State, StatesGroup


class Input(StatesGroup):
    form = State()
    url = State()
    user = State()
