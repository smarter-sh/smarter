ADR-055: App Builder's Page Follows an App Through Streamed Events
==================================================================

Status
------
Accepted.

Context
-------
Much of what happens to an app in App Builder (:doc:`ADR-052 <052-app-builder>`) happens away from the browser. Its team works
for minutes in Celery workers, manifests are applied one after the other, and a folder on the person's computer changes files
at any time. The page used to learn of it by reading the whole project every three seconds, which is late for the person and
repetitive for the server.

Smarter already announces each of these operations with a Django signal. A signal reaches only the process that sent it,
though, and that is often a worker, while the person's browser is connected to a web server.

Decision
--------
1. **A signal becomes an event through a receiver.** The receiver runs in the process that sent the signal. It
   publishes a small event in Redis once the database transaction has committed, so that whoever reads the app because of
   the event finds the change.

2. **Redis Pub/Sub carries the event to the web servers.** Each web server process has one subscription, shared by all the
   pages that are open in it, and passes an event on to the pages of that app.

3. **The browser receives Server-Sent Events.** They are plain HTTP in one direction, which is all that is needed, and the
   browser connects again by itself.

4. **The stream belongs to the authenticated session.** Only the signed-in owner of an app can open it, and nobody else, a
   superuser included. A stream ends after five minutes. The browser then connects again, and the session is checked again.

5. **An event is a hint.** It says which part of the app changed, with ids and statuses only. Names, paths, messages and
   errors stay on the server. The page reads the change through the api, whose own checks apply.

6. **The page works without the stream.** An event that is sent while nobody listens is lost, so the page reads the app
   once each time it connects, and every 30 seconds while it is connected. Without a stream it reads every three seconds.

7. **The plumbing is in the library.** :mod:`smarter.lib.cache.broadcast` manages Redis, and
   :mod:`smarter.lib.django.http.event_stream` the streams. App Builder adds its event, its receivers and one view. It is
   the only app that uses them so far.

Alternatives Considered
-----------------------
- **Reading more often.** Rejected: every open page would cost more requests, most of which find nothing new.
- **WebSockets.** Rejected: the page has nothing to send that a request doesn't do already.
- **The change itself in the event.** Rejected: private text would pass through another channel, with checks of its own to
  keep right, and a lost event would leave the page wrong rather than late.
- **A table of events, or a Redis Stream.** Rejected: a record of events is only needed if a missed one matters, and here
  the page reads the app again.

Consequences
------------
**Positive:**

- The page changes within about a second, including for work that is done in a worker.
- Another part of the platform can stream events with a few lines of code.

**Negative:**

- Each open page holds a connection of its web server. A process accepts 50 streams, and refuses more, so that other
  requests keep their share. A refused page reads the app every few seconds, as before. A hidden tab gives its connection back.
- A signal that nobody announces is seen only at the next regular reading, up to 30 seconds later.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`
- :doc:`ADR-034: The Web Console API <034-web-console-api>`
- :doc:`ADR-037: Orchestration Runtime <037-orchestration-runtime>`
- :doc:`ADR-052: App Builder Designs an Application in a Conversation <052-app-builder>`
