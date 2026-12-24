# The web console's backend

`smarter.apps.backoffice.console` (app label `console`) is the Django side of the web console, the single-page React
app in [smarter-sh/smarter-console](https://github.com/smarter-sh/smarter-console). Django answers every console path
with the console's `index.html`, and the console reads its data from the apis that this app serves.

| Module                                  | What it does                                                                |
| --------------------------------------- | --------------------------------------------------------------------------- |
| `views/api/`                            | The console's api, `/api/web/console/`: search, resource detail, the routes |
| `session/`                              | The console session, `GET /api/web/session/`, and its JSON Schema           |
| `context_processors.py`                 | The sidebar's links and the frame                                           |
| `resource_detail.py`, `dependency_tree.py` | The detail dialog that every resource list opens                         |
| `search.py`                             | The global search box                                                       |
| `console_pages.py`                      | The url of each kind's manifest page                                        |
| `diagrams/`                             | The diagrams of a resource, and their contract                              |
| `reports/`, `api/web/reports/`          | The Reports page                                                            |
| `views/terminal_emulator/`              | The server log stream and the superuser terminal                            |
| `views/dropzone/`                       | The Manifest Drop Zone page                                                 |
| `management/commands/`                  | The console's translation catalogs and contract schemas                     |
| `dashboard/`                            | What only the dashboard page uses: its widgets' views, the Slack and blog feeds |

Its Celery tasks keep the names of the app's former label, `smarter.apps.dashboard.tasks.*`, which Celery Beat's
schedule uses. See the [developer reference](https://docs.smarter.sh/smarter-framework/developer-reference/smarter-console.html).
