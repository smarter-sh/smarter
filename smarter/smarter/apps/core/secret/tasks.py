# pylint: disable=W0613,C0115,R0913
"""
Celery tasks of the secret app, of which there are none.

Smarter uses Celery for work that takes longer than a web request should, such as deploying an application. Encrypting
a password, saving it and reading it take milliseconds, and the user should learn at once whether it was stored. They
therefore happen during the request itself. This also keeps the plain text out of the task queue.
"""
