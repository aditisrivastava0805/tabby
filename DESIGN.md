# Design guide

The look and feel for Tabby, the bill splitter app. Every page follows this file, and every style uses the variables in `frontend/src/tokens.css`.

## Feel

Warm and playful, like a social app: friendly people-first screens, rounded shapes, soft color, small moments of delight. Money still has to read clearly and calmly; playful never means hard to trust.

- Light mode only.
- Laptop and phone: design at laptop/desktop width (content max width 720px, centered) and make every page work on a phone held at a restaurant table: no horizontal scroll, nothing clipped, 44px tap targets, the main action within thumb reach (pinned to the bottom on narrow screens). S-D did this (decisions 138-141 in docs/decisions.md).

## Color

| Role | Token | Value | Use |
| --- | --- | --- | --- |
| Primary | `--color-primary` | #005F73 dark teal | Main buttons, links, active tab, focus ring |
| Primary soft | `--color-primary-soft` | #E6F2F4 | Selected chips, highlighted rows |
| Background | `--color-bg` | #F8FAFC bright snow | Page background |
| Surface | `--color-surface` | #FFFFFF | Cards, sheets, inputs |
| Warm accent | `--color-accent` | #EE9B00 amber | Celebration moments, badges, illustrations. Fills only; never small text on white |
| Text | `--color-text` | #1F2937 | Body text |
| Muted text | `--color-text-muted` | #5B6472 | Secondary text, captions |
| You're owed | `--color-owed` | #047857 | Positive balances |
| You owe | `--color-owe` | #BB3E03 | Negative balances |
| Pending | `--color-pending` | #92400E on #FFF7E6 | "Sending", "pending" badges |
| Error | `--color-error` | #AE2012 | Validation errors, failed sends |

Rules:

- Color never carries meaning alone: balances always say "you're owed" or "you owe" (or show + / −) next to the color.
- One primary button per screen. Secondary actions are outlined or text buttons.
- All text pairs meet WCAG AA contrast (4.5:1); the values above were checked.

## Type

- Font: Plus Jakarta Sans, bundled with the app via the `@fontsource/plus-jakarta-sans` package (no CDN), falling back to the system font.
- Monospace (`--font-mono`): system fonts only, nothing bundled: `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`. Only for machine output, such as the demo's runner log on the settle-up status page, at the small size.
- Scale: display 28px bold (page titles, the big balance on a card), heading 20px bold, body 16px, small 14px medium.
- Money uses tabular numerals (`.money` class) so amounts line up, and always shows two decimals and a $ sign.
- Sentence case everywhere ("Add an outing", not "Add An Outing").

## Spacing and shape

- Spacing steps of 4px: 4, 8, 12, 16, 24, 32, 48.
- Corners: inputs and chips 10px, cards 16px, buttons, avatars and badges fully rounded (pill).
- Cards: white on the snow background, soft shadow (`--shadow-card`), 16px padding on mobile, 24px on desktop.
- Generous white space; one idea per card.

## Components

- **Buttons:** pill-shaped, 44px tall minimum (easy to tap). Primary = teal fill, white text. Secondary = teal outline. Hover darkens (only on devices that hover, decision 143); pressed scales to 98%; disabled is 40% opacity with no hover.
- **Inputs:** white, 1px border, 10px radius, 44px tall; label above, helper or error text below in small type. Money inputs are right-aligned with a fixed "$".
- **Person avatar:** a circle with initials on one of the six pastel avatar colors, chosen from the person's name (an FNV-1a hash, `avatar.js`) so it's always the same color. Sizes 32px (lists) and 48px (headers), and 24px in step 4's share strip (decision 142).
- **Person chip (who had what):** avatar + name in a pill. Unselected: white with border. Selected: teal-soft fill, teal border, a check mark in a fixed slot, so a chip is the same width either way. Tapping toggles with a quick scale animation.
- **Balance badge:** pill with sign and amount: green-soft background and green text for owed, red-orange for owe, gray for zero ("All square"). Once a settle-up has sent its requests, people have been asked, not paid: say "Everyone's been asked" / "requested", never "All square" (decision 87).
- **Status badge:** Pending (pending colors), Sending (pending colors with a pulsing dot), Delivered (green with a check), Failed (error colors).
- **Step header (add-outing flow):** "Step 2 of 5" plus a thin teal progress bar; Back and Next pinned to the bottom on narrow screens; step 4 adds a share strip above them on a phone (decision 142; hidden at 720px and up).
- **Empty states:** a friendly line and one clear action, e.g. "No outings yet. Add your first one!" with a small emoji or illustration.
- **Toasts:** bottom of screen, white card, auto-dismiss after 3 seconds.

## Motion and delight

- Transitions 120 to 200ms with a soft ease; nothing bouncy on money.
- Small rewards: when you watch a settle-up deliver its last request ("Everyone's been asked! 🎉"), a full-window confetti burst: two cannons in the bottom corners, about 200 pieces of 10-14px in primary, accent, owed, owe and white, about 2.8 s, then it fades and removes itself. Clicks pass through it. Once per settle-up: never on a refresh or a later visit.
- Respect "reduce motion": no animation when the system asks for it. One owner-approved exception: instead of the confetti, the 🎉 heading scales in once (200ms).

## Voice

Short, warm and plain. Talk about people, not transactions.

- "Drew owes you $9.22", not "Payment obligation pending".
- "Who had what?", not "Assign line items".
- "Sending requests…" then "Everyone's been asked!"
- Errors say what to do: "This doesn't add up to the receipt total ($131.66). Check the prices?"

## Rules for agents

- Use only the variables in `tokens.css`. No new colors, fonts, shadows or radii without asking.
- Reuse the components above; don't create a second style for the same thing.
- Every page needs its empty, loading and error state.
- Check each screen at laptop width (1280px) and at 375px: run `npm run check:phone` in `frontend/` (horizontal scroll, clipping, tap targets, pinned actions) and look through its screenshots.
- A link that is a line's main text (not a word in a sentence) gets `.tap-link`, so it's 44px tall to tap. A link that opens what its whole row describes (Activity) gets `.row-link`: it covers the row, with no underline and a "›" at the end; a row with nowhere to go shows none of that.
- Hover styles go inside `@media (hover: hover)` (decision 143).
