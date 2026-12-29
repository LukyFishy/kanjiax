try:
    from api.http_util import make_handler
except ImportError:
    from http_util import make_handler
from web import api_status

handler = make_handler(api_status)
