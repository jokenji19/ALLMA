"""Exact money values and attributed data shared by comparison tools."""
from dataclasses import dataclass
from decimal import Decimal
import re

AMOUNT = r'[0-9]{1,12}(?:[.,][0-9]{1,2})?'
UNIT = r'€|euros?|EUR|\$|USD|dollars?|d[oó]lar(?:es)?|£|GBP|pounds?|libras?'
MONEY = rf'(?P<amount>{AMOUNT})\s*(?P<unit>{UNIT})'
NAME = r'[^\W_][\w’\'-]*(?: [^\W_][\w’\'-]*){0,4}'
CLAUSES = re.compile(r'[;?!\n]+|\.(?=\s|$)')
UNCERTAIN_START = {'se', 'if', 'si', 'forse', 'maybe', 'quizás', 'supponiamo', 'suppose', 'supón', 'credo'}
UNITS = {
    'EUR': ('€', 'euro', 'euros', 'eur'),
    'USD': ('usd',),
    'GBP': ('gbp',),
    'dollar': ('$', 'dollar', 'dollars', 'dólares', 'dolares', 'dólar', 'dolar'),
    'pound': ('£', 'pound', 'pounds', 'libra', 'libras'),
}
_SYMBOLS = {'EUR': '€', 'USD': 'USD', 'GBP': 'GBP', 'dollar': '$', 'pound': '£'}


@dataclass(frozen=True)
class Limit:
    value: Decimal | int
    inclusive: bool
    minimum: bool = False

    def allows(self, value):
        if self.minimum:
            return value >= self.value if self.inclusive else value > self.value
        return value <= self.value if self.inclusive else value < self.value



@dataclass(frozen=True)
class LimitRange:
    lower: Limit
    upper: Limit

    def allows(self, value):
        return self.lower.allows(value) and self.upper.allows(value)

    @property
    def empty(self):
        return self.lower.value > self.upper.value or (
            self.lower.value == self.upper.value
            and not (self.lower.inclusive and self.upper.inclusive)
        )


def evaluate_limits(limits, measurements):
    """Identify failed and missing requirements independently."""
    failed, missing = [], []
    for field, limit in limits.items():
        value = measurements.get(field)
        if value is None:
            missing.append(field)
        elif not limit.allows(value):
            failed.append(field)
    return failed, missing


def money_value(match):
    unit = next(key for key, aliases in UNITS.items() if match['unit'].casefold() in aliases)
    return Decimal(match['amount'].replace(',', '.')), unit


def display_decimal(value, language):
    number = format(value, 'f')
    if '.' in number:
        number = number.rstrip('0').rstrip('.')
    return number if language == 'en' else number.replace('.', ',')


def display_money(value, unit, language):
    return f'{display_decimal(value, language)} {_SYMBOLS[unit]}'
