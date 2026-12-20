// "Requests to you" (P5, decision 181): the words for one row. Only formatting:
// the amount is integer cents straight from the API.

import { formatCents } from "./money.js";
import { shortDate } from "./insights.js";

/** "You owe Casey $12.50 · Tacos · Dec 20" */
export function requestWords(request) {
  return `You owe ${request.payee.name} ${formatCents(request.amount_cents)}`
    + ` · ${request.group.name} · ${shortDate(request.created_at)}`;
}
