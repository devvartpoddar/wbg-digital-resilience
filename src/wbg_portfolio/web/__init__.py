"""WBG Portfolio Review, the Shiny app over the published data (schema wbg).

`app` is what a host mounts (the applications repository, `apps/wbg/app.py`:
`from wbg_portfolio.web import app`). The pages are a Shiny Express file,
pages.py, wrapped here as an App object; about.py is the About page's text and
figure and look.py the app's own CSS and script. Every query and number is
the reader's (wbg_portfolio.reader.app); nothing here writes or calls a model.

It runs in the host's environment, which brings shiny, plotly and `kit` (the
page frame, charts and the database read every app on the box shares): this
package does not declare them, because `kit` lives in the host, which in turn
depends on this package (docs/method/dashboards.md, "Where the app runs").
"""
from pathlib import Path

from shiny.express import wrap_express_app

app = wrap_express_app(Path(__file__).with_name("pages.py"))
