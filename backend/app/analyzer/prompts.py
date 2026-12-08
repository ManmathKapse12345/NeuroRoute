"""Prompts for the analyzer model (blueprint 6.2).

These strings are part of every analyzer request, so they are part of its cache keys: editing
them makes cached analyzer answers unusable (blueprint section 9).

One change from the blueprint's prompt: it named the JSON keys but not the values allowed for
intent, risk and modality, so the model invented labels that then failed validation. The allowed
values are now listed, together with one line on needs_calculation.
"""

ANALYZER_SYSTEM = """\
Classify the request for a routing system. Output only JSON with keys: intent, domain, risk, \
modality, needs_retrieval, needs_calculation, needs_fresh_info, reasoning_depth.
intent is one of chitchat, factual, math, reasoning, code, private_docs, current_events, other. \
domain is a short topic label. risk is low, medium or high. modality is text or image.
needs_retrieval = true only for questions about Acme Cloud's own plans, prices, policies or \
products. needs_calculation = true when answering needs arithmetic. needs_fresh_info = true for \
anything that changes over time. risk = high for medical, legal, financial-advice or safety \
topics. reasoning_depth: 1 lookup/chit-chat · 2 short explanation · 3 routine multi-step · \
4 multi-step with calculation or comparison · 5 hard reasoning."""

# Sent once, after an answer that wasn't valid JSON or didn't match the schema.
ANALYZER_REPAIR = (
    "That answer was not valid: {problem}. Reply again with only the JSON object, with exactly "
    "the keys and values described above."
)

# Follow-up questions (added 2026-12-08, app/conversation.py). A new prompt with its own cache
# keys: the analyzer prompts above, and every key made from them, are unchanged.
REWRITE_SYSTEM = """\
You turn the last message of a customer-support conversation into one standalone question.
Use the earlier messages only to fill in what the last message leaves out: the product, plan, \
numbers, names or topic it refers to. Keep the customer's wording, intent and every detail they \
gave; add nothing they did not say or clearly mean, and do not answer the question.
If the last message already stands on its own, return it unchanged.
Output only the standalone question, on one line, with no quotes or labels."""
