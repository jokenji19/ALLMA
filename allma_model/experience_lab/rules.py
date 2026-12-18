"""Represent rules and test candidates using distinct observations."""

import argparse
from dataclasses import dataclass
from fractions import Fraction
from functools import cache
from hashlib import sha256
from itertools import chain, combinations, product
import json
from pathlib import Path
import sqlite3
import sys

from .archive import ExperienceStore


PROTOCOL = 1
MIN_PER_OUTCOME = 2
MAX_ATTRIBUTES = 8


def _fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Threshold:
    field: str
    boundary: int
    at_least: bool

    def matches(self, values):
        value = values[self.field]
        if isinstance(value, str):
            value = Fraction(value)
        return (value >= self.boundary) is self.at_least

    def document(self):
        return {"field": self.field, "boundary": self.boundary, "at_least": self.at_least}


@dataclass(frozen=True)
class Rule:
    operator: str
    conditions: tuple[tuple[str, bool], ...]
    thresholds: tuple[Threshold, ...] = ()
    groups: tuple["Rule", ...] = ()

    def matches(self, values):
        combine = all if self.operator == "all" else any
        terms = chain((values[name] is expected for name, expected in self.conditions),
                      (guard.matches(values) for guard in self.thresholds),
                      (child.matches(values) for child in self.groups))
        return combine(terms)

    @property
    def predicates(self):
        return (*self.conditions, *((guard.field, guard) for guard in self.thresholds),
                *(term for child in self.groups for term in child.predicates))

    def document(self):
        document = {"operator": self.operator, "conditions": dict(self.conditions)}
        if len(self.thresholds) == 1:
            document["threshold"] = self.thresholds[0].document()
        elif self.thresholds:
            document["thresholds"] = [guard.document() for guard in self.thresholds]
        if len(self.groups) == 1:
            document["group"] = self.groups[0].document()
        elif self.groups:
            document["groups"] = [child.document() for child in self.groups]
        return document

    def expression(self):
        terms = [name if expected else "non " + name for name, expected in self.conditions]
        terms.extend(f"{guard.field} {'≥' if guard.at_least else '<'} {guard.boundary}" for guard in self.thresholds)
        terms.extend(f"({child.expression()})" for child in self.groups)
        return (" e " if self.operator == "all" else " o ").join(terms)


def _scope(target, attributes):
    if not isinstance(attributes, (list, tuple)) or not 1 <= len(attributes) <= MAX_ATTRIBUTES:
        raise ValueError(f"Scegli da uno a {MAX_ATTRIBUTES} attributi osservabili")
    if any(not isinstance(name, str) or not name.strip() for name in [target, *attributes]):
        raise ValueError("Il bersaglio e gli attributi richiedono un nome")
    if target in attributes or len(set(attributes)) != len(attributes):
        raise ValueError("Il bersaglio e gli attributi devono essere distinti")
    return tuple(sorted(attributes))


def _clause(operator, terms, groups=()):
    return Rule(operator, tuple(term for term in terms if isinstance(term, tuple)),
                tuple(term for term in terms if isinstance(term, Threshold)), groups)


def _grouped_rules(conditions, thresholds):
    # Three distinct predicates give one outer term and one two-term clause.
    terms = [*conditions, *thresholds]
    for index, outer in enumerate(terms):
        group = terms[:index] + terms[index + 1:]
        for root, nested in (("all", "any"), ("any", "all")):
            yield _clause(root, (outer,), (_clause(nested, group),))


def _paired_rules(conditions, thresholds):
    terms = (*conditions, *thresholds)
    # Keep the first term in the first group so equivalent permutations occur once.
    for partner in range(1, len(terms)):
        first = (terms[0], terms[partner])
        second = terms[1:partner] + terms[partner + 1:]
        for root, nested in (("all", "any"), ("any", "all")):
            yield Rule(root, (), groups=(_clause(nested, first), _clause(nested, second)))


def _literals(attributes, count):
    return (tuple(zip(names, values)) for names in combinations(attributes, count)
            for values in product((False, True), repeat=count))


def _rules(attributes, *, measurements=(), boundaries=(), intervals=False, compose=False):
    conditions = [literals for count in (1, 2) for literals in _literals(attributes, count)]
    for literals in conditions:
        yield Rule("all", literals)
        if len(literals) == 2:
            yield Rule("any", literals)
    triples = list(_literals(attributes, 3)) if compose else []
    for literals in triples:
        yield from _grouped_rules(literals, ())
    if compose:
        for literals in _literals(attributes, 4):
            yield from _paired_rules(literals, ())
    options = [tuple(Threshold(field, boundary, at_least)
                     for boundary, at_least in product(boundaries, (False, True))) for field in measurements]
    guard_sets = [(guard,) for field_options in options for guard in field_options]
    if len(options) == 2:
        guard_sets.extend(product(*options))
    for guards in guard_sets:
        for literals in [(), *conditions]:
            yield Rule("all", literals, guards)
            if len(literals) + len(guards) > 1:
                yield Rule("any", literals, guards)
            if compose and len(literals) + len(guards) == 3:
                yield from _grouped_rules(literals, guards)
            if compose and len(literals) + len(guards) == 4:
                yield from _paired_rules(literals, guards)
        if len(guards) == 1:
            for literals in triples:
                yield from _paired_rules(literals, guards)
    if intervals:
        for field in measurements:
            for lower, upper in combinations(boundaries, 2):
                inside = (Threshold(field, lower, True), Threshold(field, upper, False))
                outside = (Threshold(field, lower, False), Threshold(field, upper, True))
                for literals in [(), *conditions]:
                    yield Rule("all", literals, inside)
                    yield Rule("any", literals, outside)


def _observation(experience, target, attributes):
    events = {event["id"]: event for event in experience["timeline"]}
    current = [row for row in experience["interpretations"] if row["current"]]
    if any(row["verification"] == "conflicting" for row in current):
        return None, "contested_interpretation"
    accepted = {row["id"]: row for row in current if row["verification"] == "success"}
    relations = [(identifier, relation) for identifier in accepted
                 for relation in events[identifier]["data"]["relations"]]
    subjects = {rel["subject"] for _, rel in relations if rel["predicate"] == target}
    if len(subjects) != 1:
        return None, "ambiguous_subject" if subjects else "no_verified_target"
    subject = next(iter(subjects))
    names = {target, *attributes}
    values, premises, used = {}, set(), set()
    for identifier, relation in relations:
        name, value = relation["predicate"], relation["object"]
        if relation["subject"] != subject or name not in names:
            continue
        if type(value) is not bool:
            return None, "non_boolean_fact"
        if name in values and values[name] is not value:
            return None, "conflicting_facts"
        values[name] = value
        premises.update(relation["premises"])
        used.add(identifier)
    if values.keys() != names:
        return None, "missing_attributes"
    checks = [events[check_id] for identifier in sorted(used)
              for check_id in accepted[identifier]["assessments"]
              if events[check_id]["data"]["verdict"] == "success"]
    evidence = {identifier for check in checks for identifier in check["data"]["evidence"]}
    return {
        "experience": experience["experience"],
        "subject": subject,
        "attributes": {name: values[name] for name in attributes},
        "outcome": values[target],
        "provenance": {
            "interpretations": [{"id": key, "source": events[key]["source"]} for key in sorted(used)],
            "premises": sorted(premises),
            "assessments": [check["id"] for check in checks],
            "evidence": [{"id": key, "source": events[key]["source"]} for key in sorted(evidence)],
        },
    }, None


def _samples(store, target, attributes, *, seen_stimuli=(), previous=(), separate_from=()):
    observations, excluded, ids, stimuli = [], [], [], set()
    unique = set()
    previous_stimuli, previous_ids = set(seen_stimuli), set(separate_from)
    previous_labels = {(_vector(row, attributes), row["outcome"]) for row in previous}
    for experience in store.snapshot():
        identifier = experience["experience"]
        if identifier in previous_ids:
            raise ValueError(f"Esperienza presente in entrambi gli archivi: {identifier}")
        ids.append(identifier)
        stimulus = experience["timeline"][0]["data"]
        normalized = {key: " ".join(text.casefold().split()) for key, text in stimulus.items()}
        signature = _fingerprint(normalized)
        stimuli.add(signature)
        observation, reason = _observation(experience, target, attributes)
        if observation is not None:
            vector = _vector(observation, attributes)
            key = (vector, observation["outcome"])
            opposite = (vector, not observation["outcome"]) in previous_labels
            if key in unique:
                reason = "duplicate_observation"
            elif not opposite and (signature in previous_stimuli or key in previous_labels):
                reason = "seen_in_formation"
            else:
                unique.add(key)
        if reason:
            excluded.append({"experience": identifier, "reason": reason})
        else:
            observations.append(observation)
    return {"experiences": ids, "stimuli": sorted(stimuli), "observations": observations, "excluded": excluded}


def _vector(example, attributes):
    return tuple(example["attributes"][name] for name in attributes)


def _conflict(examples, attributes):
    labels = {}
    for example in examples:
        key = _vector(example, attributes)
        outcome = example["outcome"]
        if key in labels and labels[key] is not outcome:
            return True
        labels[key] = outcome
    return False


def _enough(examples):
    positives = sum(example["outcome"] for example in examples)
    return min(positives, len(examples) - positives) >= MIN_PER_OUTCOME


def _fit(examples, attributes):
    if _conflict(examples, attributes):
        return "conflicting_examples", []
    if not _enough(examples):
        return "insufficient_examples", []
    candidates = [rule for rule in _rules(attributes)
                  if all(rule.matches(row["attributes"]) is row["outcome"] for row in examples)]
    if not candidates:
        return "out_of_scope", []
    return ("ambiguous" if len(candidates) > 1 else "candidate"), candidates


def _discriminating_cases(candidates, examples, attributes, domains=None, *, reserve_per_outcome=0,
                          allow_relevance=False):
    if len(candidates) < 2:
        return []
    seen = {_vector(example, attributes) for example in examples}
    if domains is None:
        domains = [(False, True)] * len(attributes)
    vectors = [vector for vector in product(*domains) if vector not in seen]
    cases = [dict(zip(attributes, vector)) for vector in vectors]
    if reserve_per_outcome:
        relevance = {}
        if allow_relevance and len(attributes) == 4:
            for field in attributes:
                relevance[field] = sum(1 << i for i, rule in enumerate(candidates)
                                       if any(key == field for key, _ in rule.predicates))
        order = _plan_qualitative_questions(tuple(_outcome_masks(candidates, cases)), len(cases),
                                            reserve_per_outcome, relevance)
        if order and isinstance(order[0], str):
            return order
        return [cases[index] for index in order[:3]]
    if any(rule.thresholds or rule.groups for rule in candidates):
        counts = _mixed_votes(candidates, cases)
    else:
        counts = (sum(rule.matches(values) for rule in candidates) for values in cases)
    ranked = []
    for vector, values, yes in zip(vectors, cases, counts):
        split = min(yes, len(candidates) - yes)
        if split:
            ranked.append((-split, vector, values))
    ranked.sort(key=lambda case: case[:2])
    return [values for _, _, values in ranked[:3]]


def _outcome_masks(candidates, cases):
    # Each predicate is evaluated once per case. Whole masks can then be
    # combined and tallied together instead of testing every rule on every case.
    predicates = {term for rule in candidates for term in rule.predicates}

    def mask(matches):
        flags = bytearray((len(cases) + 7) // 8)
        for index, values in enumerate(cases):
            if matches(values):
                flags[index // 8] |= 1 << (index % 8)
        return int.from_bytes(flags, "little")

    masks = {(field, term): mask(term.matches if isinstance(term, Threshold)
                                else lambda values: values[field] is term) for field, term in predicates}
    full_mask = (1 << len(cases)) - 1

    def matches(rule):
        terms = [masks[term] for term in rule.conditions] + [masks[(guard.field, guard)] for guard in rule.thresholds]
        terms.extend(matches(child) for child in rule.groups)
        result = full_mask if rule.operator == "all" else 0
        for term in terms:
            result = (result & term) if rule.operator == "all" else (result | term)
        return result

    return (matches(rule) for rule in candidates)


def _mixed_votes(candidates, cases):
    bit_planes = []
    for votes in _outcome_masks(candidates, cases):
        for level, plane in enumerate(bit_planes):
            if not votes:
                break
            bit_planes[level], votes = plane ^ votes, plane & votes
        if votes:
            bit_planes.append(votes)
    return (sum(((plane >> index) & 1) << level for level, plane in enumerate(bit_planes))
            for index in range(len(cases)))


def _set_bits(mask):
    while mask:
        bit = mask & -mask
        yield bit
        mask ^= bit


def _plan_qualitative_questions(predictions, case_count, reserve, relevance=None):
    available = (1 << case_count) - 1
    candidates = (1 << len(predictions)) - 1
    votes = {bit: sum(1 << index for index, mask in enumerate(predictions) if mask & bit)
             for bit in _set_bits(available)}

    @cache
    def options(live, unused):
        losses = dict.fromkeys(_set_bits(unused), 0)
        viable = 0
        for candidate in _set_bits(live):
            yes = predictions[candidate.bit_length() - 1] & unused
            no = unused ^ yes
            if min(yes.bit_count(), no.bit_count()) >= reserve:
                viable |= candidate
                critical = ((yes if yes.bit_count() == reserve else 0)
                            | (no if no.bit_count() == reserve else 0))
                for bit in _set_bits(critical):
                    losses[bit] |= candidate
        choices = []
        for bit, loss in losses.items():
            yes = live & votes[bit]
            no = live ^ yes
            split = min(yes.bit_count(), no.bit_count())
            if split:
                choices.append((loss.bit_count(), -split, bit, loss, yes, no))
        return viable, sorted(choices)

    @cache
    def reachable(live, unused):
        viable, choices = options(live, unused)
        if live.bit_count() == 1:
            return viable
        if not viable or not choices:
            return 0
        _, _, question, _, yes, no = choices[0]
        return reachable(yes, unused ^ question) | reachable(no, unused ^ question)

    @cache
    def compare(live, unused):
        # Count failed leaves, then relevance questions and total questions
        # across the possible rules. Simulated outcomes never enter the study.
        viable, branches = options(live, unused)
        if not branches:
            success = live.bit_count() == 1 and viable == live
            return (0 if success else live.bit_count(), 0, 0), None

        def score(yes, no, remaining, structural):
            left, _ = compare(yes, remaining)
            right, _ = compare(no, remaining)
            count = live.bit_count()
            return (left[0] + right[0], left[1] + right[1] + (count if structural else 0),
                    left[2] + right[2] + count)

        best = (live.bit_count() + 1, 0, 0)
        choice = None
        # Limit the branching factor on the phone. Both answers are explored
        # for each alternative, including the subsequent questions.
        width = 2 if live.bit_count() <= 12 else 1
        for loss, _, bit, _, yes, no in branches[:width]:
            if loss > best[0]:
                continue
            cost = score(yes, no, unused ^ bit, False)
            if cost < best:
                best, choice = cost, bit
        if best[0] or best[1] >= live.bit_count():
            for field, depends in relevance.items():
                yes, no = live & depends, live & ~depends
                if yes and no:
                    cost = score(yes, no, unused, True)
                    if cost < best:
                        best, choice = cost, field
        return best, choice

    viable, choices = options(candidates, available)
    if not choices:
        return []
    protected = reachable(candidates, available)
    best, question = protected, choices[0][2]
    # Follow both possible answers through the remaining questions. Keep the
    # original route if an alternative strands a candidate it could confirm.
    for _, _, bit, loss, yes, no in choices[1:]:
        if options.cache_info().currsize >= 4096:
            break
        if protected & loss or (viable & ~loss).bit_count() <= best.bit_count():
            continue
        confirmed = reachable(yes, available ^ bit) | reachable(no, available ^ bit)
        if protected & ~confirmed == 0 and confirmed.bit_count() > best.bit_count():
            best, question = confirmed, bit
    if relevance:
        cost, planned = compare(candidates, available)
        if isinstance(planned, str):
            return [planned]
        # A purely example-based route is safe to substitute if every leaf
        # can confirm. Otherwise preserve the old question when possible so
        # "non so" can still fall back to the original example sequence.
        if planned and cost[:2] == (0, 0):
            question = planned
        elif cost[1]:
            yes = candidates & votes[question]
            remaining = available ^ question
            if compare(yes, remaining)[0][0] or compare(candidates ^ yes, remaining)[0][0]:
                for field, depends in relevance.items():
                    if not depends or depends == candidates:
                        continue
                    if not compare(depends, available)[0][0] and not compare(candidates ^ depends, available)[0][0]:
                        return [field]
    order = [question, *(row[2] for row in choices if row[2] != question)]
    return [bit.bit_length() - 1 for bit in order]


def propose(store, target, attributes):
    attributes = _scope(target, attributes)
    formation = _samples(store, target, attributes)
    examples = formation["observations"]
    status, candidates = _fit(examples, attributes)
    return {
        "protocol": PROTOCOL, "target": target, "attributes": list(attributes),
        "status": status, "formation": formation,
        "candidates": [rule.document() for rule in candidates],
        "discriminating_cases": _discriminating_cases(candidates, examples, attributes),
    }


def _load_proposal(proposal):
    try:
        if proposal["protocol"] != PROTOCOL:
            raise ValueError
        target = proposal["target"]
        attributes = _scope(target, proposal["attributes"])
        formation = proposal["formation"]
        for field in ("experiences", "stimuli"):
            items = formation[field]
            if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                raise ValueError
            if len(set(items)) != len(items):
                raise ValueError
        examples = formation["observations"]
        if not isinstance(examples, list) or not all(
            type(row["outcome"]) is bool and row["experience"] in formation["experiences"]
            and row["attributes"].keys() == set(attributes)
            and all(type(value) is bool for value in row["attributes"].values())
            for row in examples
        ):
            raise ValueError
        if len({row["experience"] for row in examples}) != len(examples):
            raise ValueError
        if len({(_vector(row, attributes), row["outcome"]) for row in examples}) != len(examples):
            raise ValueError
        status, candidates = _fit(examples, attributes)
        if status != proposal["status"] or [rule.document() for rule in candidates] != proposal["candidates"]:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError("Rapporto di formazione non valido") from None
    return target, attributes, formation, candidates


def verify(proposal, store):
    target, attributes, formation, candidates = _load_proposal(proposal)
    training = formation["observations"]
    validation = _samples(
        store, target, attributes, separate_from=formation["experiences"],
        seen_stimuli=formation["stimuli"], previous=training,
    )
    examples = validation["observations"]
    trials = []
    for candidate in candidates:
        matches, counterexamples = [], []
        for row in examples:
            if candidate.matches(row["attributes"]) is row["outcome"]:
                matches.append(row["experience"])
            else:
                counterexamples.append(row["experience"])
        trials.append({"candidate": candidate.document(), "matches": matches, "counterexamples": counterexamples})
    surviving = [rule for rule, trial in zip(candidates, trials) if not trial["counterexamples"]]
    if not candidates:
        status = "no_candidate"
    elif _conflict([*training, *examples], attributes):
        status = "conflicting_validation"
    elif not surviving:
        status = "refuted"
    elif not _enough(examples):
        status = "insufficient_validation"
    else:
        status = "verified_candidate" if len(surviving) == 1 else "ambiguous"
    return {
        "protocol": PROTOCOL, "proposal_sha256": _fingerprint(proposal), "target": target,
        "status": status, "formation_status": proposal["status"], "validation": validation,
        "trials": trials, "selected": surviving[0].document() if status == "verified_candidate" else None,
        "discriminating_cases": _discriminating_cases(surviving, [*training, *examples], attributes),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    form = commands.add_parser("propose")
    form.add_argument("--target", required=True)
    form.add_argument("--attributes", required=True, nargs="+")
    commands.add_parser("verify").add_argument("proposal", type=Path)
    args = parser.parse_args(argv)
    store = ExperienceStore(args.archive)
    try:
        if args.command == "propose":
            result = propose(store, args.target, args.attributes)
        else:
            result = verify(json.loads(args.proposal.read_text(encoding="utf-8")), store)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Regole candidate: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
