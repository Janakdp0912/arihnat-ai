import os

# The older tests cover the publisher and search sources, which are off by
# default; exchange-only behaviour has its own tests in test_exchange_news.py.
os.environ["NEWS_SOURCES"] = "all"
# Likewise for the Yahoo price paths; Angel-One-only is tested in test_angelone.py.
os.environ["PRICE_SOURCE"] = "any"
os.environ["APP_PASSWORD"] = ""
