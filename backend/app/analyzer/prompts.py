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
# Second version, same day: the first ("If the last message already stands on its own, return it
# unchanged", with no word about pronouns) came back unchanged on every real follow-up in the
# local traces, so "his son" was answered without knowing whose. This one says what to replace
# and gives two examples, which are not in bench/followups.jsonl (the measurement set).
REWRITE_SYSTEM = """\
You turn the last message of a conversation into one standalone question that someone who never \
saw the conversation could understand and answer.
Replace every word in the last message that points back to the earlier messages (he, she, his, \
her, it, its, they, them, their, this, that, these, those, there, "which one", "and ...?", \
"what about ...?") with the person, product, plan, place, number or topic it refers to. Carry \
over any detail from the earlier messages that the question needs, such as the plan or the \
numbers. Keep the customer's wording, intent and every detail they gave; add nothing else, and \
do not answer the question.
Return the last message unchanged only if nothing in it points back to the earlier messages.
Output only the standalone question, on one line, with no quotes or labels.

Example 1
CONVERSATION:
Customer: Who wrote Pride and Prejudice?
Assistant: Jane Austen wrote it; it was published in 1813.
LAST MESSAGE:
where was she born?
Standalone question: Where was Jane Austen born?

Example 2
CONVERSATION:
Customer: Does Acme Cloud have preview environments?
Assistant: Yes, every pull request gets its own preview environment.
LAST MESSAGE:
do they cost extra?
Standalone question: Do Acme Cloud preview environments cost extra?"""
