"""Turn-scoped facts, with a verbatim user premise for each relation."""

from dataclasses import dataclass, replace
from fractions import Fraction


_PROPERTIES = {
    'precedes': 'order', 'conditional_precedes': 'order', 'condition_assertion': 'condition',
    'conditional_fact': 'condition',
    'same_state': 'state', 'different_state': 'state', 'state': 'state', 'state_domain': 'state',
    'multiply': 'quantity', 'add': 'quantity', 'subtract': 'quantity', 'divide': 'quantity',
    'observed_result': 'quantity', 'linear_equation': 'quantity',
    'quantity': 'quantity', 'quantity_goal': 'quantity', 'round_up': 'quantity', 'round_down': 'quantity',
    'information_gap': 'availability',
    'quantity_total': 'quantity', 'quantity_subset': 'quantity', 'quantity_add': 'quantity',
    'quantity_subtract': 'quantity', 'quantity_unchanged': 'quantity',
    'quantity_rate': 'quantity', 'unit_conversion': 'quantity',
    'percent_add': 'quantity', 'percent_subtract': 'quantity', 'percentage_base': 'quantity',
}


def _json_value(value):
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    return value


@dataclass(frozen=True)
class Relation:
    kind: str
    subject: str
    value: str | bool | Fraction | tuple[str, str] | tuple[Fraction, Fraction] | None
    text: str
    source: str = ''
    revision: int = 0
    target: str | None = None
    precision: str | None = None
    condition: tuple[str, bool] | None = None
    implication: str | None = None
    basis: str = 'user_statement'


@dataclass(frozen=True)
class ReasoningWorkspace:
    relations: tuple[Relation, ...]

    def select(self, *kinds):
        return tuple(relation for relation in self.relations if relation.kind in kinds)

    def revise(self, old, new, text, revision):
        return ReasoningWorkspace(tuple(replace(new, source=text, revision=revision)
                                        if relation is old else relation for relation in self.relations))

    def trace(self, proof):
        ids = {relation: index for index, relation in enumerate(self.relations, 1)}
        return {
            'scope': 'current_reasoning_task',
            'premises': [
                {'id': index, 'relation': relation.kind, 'subject': relation.subject,
                 'property': _PROPERTIES.get(relation.kind),
                 'value': _json_value(relation.value),
                 **({'target': relation.target} if relation.target is not None else {}),
                 **({'precision': relation.precision} if relation.precision is not None else {}),
                 **({'condition': {'name': relation.condition[0], 'value': relation.condition[1],
                                    'role': relation.implication}} if relation.condition is not None else {}),
                 'provenance': {'source': relation.basis, 'revision': relation.revision,
                                'text': relation.source or relation.text}}
                for index, relation in enumerate(self.relations, 1)
            ],
            'proof': list(dict.fromkeys(ids[relation] for relation in proof)),
        }
