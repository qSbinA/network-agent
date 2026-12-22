"""Which kind of UniFi console answers at an address. Shared by the setup tools and the self-tests.

It only opens pages that need no sign-in, and sends none. Standard library only.
"""
import http.client
import json
import ssl


def console_answer(host, port, path):
    """(status, parsed JSON or None) of one page that needs no sign-in; (None, None) without an answer."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # a console signs its own certificate
    link = http.client.HTTPSConnection(host, port, timeout=4, context=context)
    try:
        link.request("GET", path)
        answer = link.getresponse()
        return answer.status, json.loads(answer.read(200000).decode("utf-8", "replace"))
    except ValueError:
        return answer.status, None
    except (OSError, http.client.HTTPException):
        return None, None
    finally:
        link.close()


def console_kind(host, port):
    """'UniFi OS', 'self-hosted', or None, from the pages a console shows without a sign-in."""
    def is_network(answer):
        return isinstance(answer, dict) and isinstance(answer.get("meta"), dict) and answer["meta"].get("rc") == "ok"
    status, answer = console_answer(host, port, "/api/system")
    if status is None:
        return None
    if status == 200 and isinstance(answer, dict) or is_network(console_answer(host, port, "/proxy/network/status")[1]):
        return "UniFi OS"
    return "self-hosted" if is_network(console_answer(host, port, "/status")[1]) else None
