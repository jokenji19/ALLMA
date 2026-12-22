"""Port of OpenBot's handoff roster, MIT. See OPENBOT-LICENSE.txt.

Source: app/src/lib/agents/handoff-roster.ts at eef68d37ec2987174df7110e3eb99148fb28f9ce.
"""


def handoff_roster(role, visible, hidden, reachable, grantable):
    held = set(reachable)
    offered = [candidate for candidate in visible
               if candidate != role and (grantable or candidate in held)]
    shown = set(offered)
    candidates = offered + [candidate for candidate in hidden
                            if candidate != role and candidate in held and candidate not in shown]
    return candidates, sum(candidate in held for candidate in candidates)
