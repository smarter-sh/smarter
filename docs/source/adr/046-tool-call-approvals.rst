ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides
==============================================================================

Status
------
Accepted.

Context
-------
An LLMClient's tools can do things that the person in the chat shouldn't decide alone: issue a refund, email a
customer, change a record. The person may be an anonymous visitor, or the very person whom the call benefits, and
the LLM may have been talked into the call. A confirmation (an MCPClient's ``requireConfirmation``) asks the person in
the chat, so it doesn't help here. Somebody who answers for the account must allow the call, and they may take hours.

Two designs were possible. The LLM could get an immediate answer, "sent for approval", and be told the outcome later;
or the prompt could stop with the call unanswered, as a confirmation does, and continue when the decision comes. The
first leaves the LLM a result that it must remember to follow up, and a conversation that moves on while a call is
undecided. Nothing is gained by telling the LLM that a decision is pending.

Decision
--------
1. **Any tool can require an approver.** A resource says so for its own tools (an MCPClient's ``requireApproval``
   globs), and an LLMClient's ``spec.config.approval.tools`` adds tools of any kind by name. Each toolkit answers
   ``waits_for(function)``: nobody, the user, or an approver. An approver comes before any confirmation by the user.
2. **The prompt stops, and waits.** The harness answers the calls before it, and saves the thread with the call
   unanswered. The chat's result carries the call in its ``confirmation``, with ``waitsFor: approver`` and
   ``expiresAt``.
3. **A table holds the wait; the journal records only the end.** ``ToolCallApproval`` holds each request's status,
   which changes, its approvers and the exact arguments. The journal, which is append-only and kept for legal
   discovery, gets one entry when the request ends: who decided what, when, and the prompt that the decision finished.
4. **One writer decides.** Every decision, an approver's allow or deny, a cancel from the chat, and an expiry sent by
   Celery Beat, goes through one Celery task, which claims the request with ``select_for_update`` only while it is
   pending. The task then continues the same prompt in the worker, inside a context that alone lets the call run, and
   charges it as the waiting prompt would have been charged.
5. **The approved arguments run.** The call that runs is the one in the stored thread, which the approver saw. The
   person in the chat can never allow it: their allow is refused, their deny cancels the request, and any other prompt
   is answered with the request that waits, without changing the thread.
6. **Approvers belong to the account.** They are the users that the LLMClient names, or else the account's admins,
   never the requester. Each gets an email that names the tool and links to the console's Approvals page, never the
   arguments. The chat never learns who the approvers are.

Alternatives Considered
-----------------------
- **An immediate "pending" answer to the LLM.** Rejected for the reasons in the context.
- **Journal entries for each state.** The journal is append-only, and a pending list needs a status that changes.
- **Recording the request in the http request.** Request-time writes are queued to a worker, as every other write
  of a prompt is. The short window before the row exists is safe: a call that no longer waits when its decision
  arrives makes the decision fail, and never runs.

Consequences
------------
**Positive:**

- A consequential call runs only on the word of somebody who answers for it, with the arguments they saw.
- The conversation reads as if the call had run, or been refused, when it was made.
- The journal holds one entry per request, with the whole story.

**Negative:**

- The chat can't continue while a request waits, which may be hours.
- The decided prompt runs in a worker, so the chat learns of its answer when it is opened again, or polls.
- An approver's note reaches the LLM, so an approver can steer it, as any user of the account can.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`, whose queue functions record and decide requests
- :doc:`ADR-045: One Prompt Lifecycle <045-harness-base-class>`, whose lifecycle stops and continues the prompt
