ADR-047: The Manifest Chooses Where an Action Goes, and the LLM Only What It Says
=================================================================================

Status
------
Accepted.

Context
-------
An assistant that can only talk leaves the person to do the rest. A visitor who needs a callback or a seat in a full
course needs somebody at the organization to hear about it, so an LLMClient needs a way to act outside the chat: send
an email, or post to Slack. An LLM that can send email can also be talked into sending it, by the person or by text
hidden in a web page or a tool's result, and a message that it chose to send to an address that it chose is the
plainest form of the confused deputy.

Requiring an approver for every action, as :doc:`ADR-046 <046-tool-call-approvals>` allows, would make the feature
useless for its main case: a visitor asking for help outside office hours. The operator who sets up the channel is
the one who answers for it.

Decision
--------
1. **Actions are built-in tools, set up in the LLMClient's manifest.** ``spec.config.actions`` lists them:
   ``email`` (``to``, ``subjectPrefix``) and ``slack`` (``channel``). They are not a plugin kind, as memory isn't: an
   action belongs to the one LLMClient that the manifest describes.
2. **The manifest chooses the destination; the LLM writes only the content.** The tools' only arguments are a subject
   and a text. Smarter reads the destination from the manifest when it sends, never from the call.
3. **The operator chooses which Slack channels exist for actions.** The bot token is the platform's, so
   ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS`` lists the channels that any LLMClient may name. Applying a manifest
   that names another fails. The check is the broker's, at apply, and again when the worker posts: the manifest model
   only describes the shape, so that ``describe`` still reads an LLMClient whose channel the operator later removed.
   Such an LLMClient is no longer offered the tool.
4. **Every action is screened, queued and capped.** Its text passes the LLMClient's output Guardrails, as a reply
   does. A worker sends it, through ``tasks/queue.py`` (:doc:`ADR-030 <030-task-queues>`), and the LLM is told that
   it was queued. Slack text is escaped, so it can't mention a channel or a person. ``maxPerConversation`` counts the
   conversation's action calls in its thread, so no table is needed. Actions are never cached.
5. **Approval stays optional.** An action needs nobody's agreement, but each tool names its resource (``email``,
   ``slack``), so an LLMClient's ``spec.config.approval.tools`` can require an approver for it, as for any tool.

Alternatives Considered
-----------------------
- **An address or channel chosen by the LLM.** Rejected: it is the attack that this design exists to prevent.
- **Email to the signed-in user.** Rejected: a deployed chat knows the embedding application's user id, not an
  email address.
- **Webhooks and ticketing systems as actions.** Not needed: an ApiPlugin's POST, or an Extension, already does them,
  with the same Guardrails.
- **A channel check in the manifest model.** Rejected for the reason in decision 3.

Consequences
------------
**Positive:**

- A message that steers the LLM can make it write an email or a Slack message, but never send one anywhere that the
  manifest and the operator didn't choose.
- An LLMClient can reach a person at any hour, with no code and no plugin.

**Negative:**

- ``validate`` accepts a manifest whose Slack channel the platform doesn't allow; ``apply`` refuses it.
- An action's text is the LLM's, so a steered LLM can still send unwanted words to the right place, within the
  Guardrails and the conversation's cap.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`, whose queue functions send the actions
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`,
  which an LLMClient may apply to its actions
