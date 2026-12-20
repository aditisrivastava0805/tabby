"""Activity feed text (S-D, decision 133).

A pure function: one stored entry and a person-id -> name map in, one line of
text out. No Flask, no database, and no money math: an amount is the whole
cents the runner sent, copied into the entry; a count is a settle-up's
payment_count. Names, never "you": the feed is the group's shared log.
"""

from insights import dollars, plural


def entry_text(entry, names):
    """entry: a row of the activity table (store.group_activity)."""
    kind = entry["kind"]
    who = names[entry["actor_id"]] if entry["actor_id"] is not None else None
    title = entry["title"]
    if kind == "outing_added":
        return f"{who} added {title}"
    if kind == "outing_edited":
        old = entry["old_title"]
        return f"{who} edited {old} (now {title})" if old else f"{who} edited {title}"
    if kind == "outing_deleted":
        return f"{who} deleted {title}"
    if kind == "settled_up":
        count = entry["count"]
        detail = "no requests needed" if count == 0 else plural(count, "request")
        return f"{who} settled up ({detail})" if who else f"Settled up ({detail})"
    if kind in ("marked_paid", "unmarked_paid"):
        amount = dollars(entry["amount_cents"])
        payer, payee = names[entry["payer_id"]], names[entry["payee_id"]]
        if kind == "unmarked_paid":
            other = f"to {payee}" if who == payer else f"from {payer}"
            return f"{who} unmarked {amount} {other}"
        if who == payer:
            return f"{who} marked {amount} to {payee} as paid"
        return f"{who} marked {amount} from {payer} as paid"
    if kind == "member_added":
        if entry["actor_id"] == entry["person_id"]:
            return f"{who} joined the group"   # X2: accepted an invite link
        return f"{who} added {names[entry['person_id']]} to the group"
    raise ValueError(f"unknown activity kind: {kind}")
