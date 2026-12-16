# Copyright 2026 IBM Corp. All Rights Reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#    http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Emulate WS-API behavior on top of the BCPII demon.
"""

# Needed for using "|" in type annotations on Python <3.10
from __future__ import annotations

import io
import re
import json
from typing import Optional

from requests_unixsocket import Session as UnixRequestSession
from requests import Request, RequestException, Response, status_codes
from requests.structures import CaseInsensitiveDict
from pydantic import BaseModel, Field, ConfigDict

from .._constants import HMC_LOGGER_NAME
from .._logging import get_logger
from .._transport import Transport
from ._constants import SESSION_ID
from ._errors import check_no_query_params, check_no_session_header, \
    check_request_model, check_session_header, check_no_body, \
    WSAPIErrorResponse

HMC_LOGGER = get_logger(HMC_LOGGER_NAME)


class LogonRequest(BaseModel):
    """
    Pydantic specification of the request body for POST /api/logon.
    """
    model_config = ConfigDict(extra="forbid")

    # Pydantic needs "Optional[...]" and does not support "...|None":
    userid: Optional[str] = None
    password: Optional[str] = None
    new_password: Optional[str] = \
        Field(None, alias="new-password")
    multi_factor_authentication_code: Optional[str] = \
        Field(None, alias="multi-factor-authentication-code")
    client_tag: Optional[str] = \
        Field(None, alias="client-tag")
    rsa_securid_passcode: Optional[str] = \
        Field(None, alias="rsa-securid-passcode")
    authentication_code: Optional[str] = \
        Field(None, alias="authentication-code")
    login_url: Optional[str] = \
        Field(None, alias="login-url")
    authorization_code: Optional[str] = \
        Field(None, alias="authorization-code")
    state: Optional[str] = None


def hdl_post_logon(
        session, req_session, request, verify, timeout):
    """
    Handler function for POST /api/logon

    Raises:
      WSAPIErrorResponse: Error that should lead to a WS-API error response
        for the zhmcclient.Session.
      other: Other zhmcclient exceptions (e.g. ConnectionError).
    """
    check_no_query_params(request)
    check_no_session_header(request)
    check_request_model(request, LogonRequest)

    # Since the user identity is determined from the effective UID of
    # the zhmcclient application process driving requests against the
    # BCPII demon, any input parameters that are related to identifying the
    # user in the Logon operation are superflous.
    # In order to be as compatible as possible to the HMC Logon operation, we
    # ignore such input parameters.

    # Perform BCPII operation to validate that the JWT works
    HMC_LOGGER.debug("Listing targetable HMCs")

    hmc_uri = "/api/console/operations/list-targetable-hmcs"
    hmc_url = session.base_url + hmc_uri
    headers = {}
    try:
        resp = req_session.get(
            hmc_url, headers=headers, verify=verify, timeout=timeout)
    except RequestException as exc:
        raise WSAPIErrorResponse(
            request=request, status_code=500, reason=12,
            message=f"BCPII test operation 'List Targetable HMCs' "
            f"failed: {exc.__class__.__name__}: {exc}")

    hmc_targets = [hmc["target-name"] for hmc in resp.json()["hmcs"]]
    HMC_LOGGER.debug("Targetable HMCs: %r", hmc_targets)

    # The created session ID is returned for compatibility with the WS-API,
    # but it will be ignored in any subsequent API calls.
    session_id = SESSION_ID

    response_body = {
        "api-session": session_id,
        "notification-topic": None,  # TODO: Support for notifications
        "job-notification-topic": None,  # TODO: Support for notifications
        "api-major-version": 5,
        "api-minor-version": 1,
        "password-expires": -1,
        "session-credential": None,  # TODO: Should this also be session_id
    }
    response_headers = {
        "X-API-Session": session_id,
        "X-API-Available-Target-Names": ",".join(hmc_targets),
    }
    status_code = 200

    HMC_LOGGER.debug(
        "Returned POST /api/logon: %s, %s", status_code, response_body)

    body_bytes = json.dumps(
        response_body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return make_response(
        status_code=status_code, body=body_bytes, headers=response_headers)


def hdl_delete_session(session, req_session, request, verify, timeout):
    # pylint: disable=unused-argument
    """
    Handler function for DELETE /api/sessions/this-session.

    Raises:
      WSAPIErrorResponse: Error that should lead to a WS-API error response
        for the zhmcclient.Session.
      other: Other zhmcclient exceptions (e.g. ConnectionError).
    """
    session_id = session.session_id

    check_no_query_params(request)
    check_session_header(request, session_id)
    check_no_body(request)

    # No session ID to delete

    status_code = 204

    HMC_LOGGER.debug(
        "Returned DELETE /api/sessions/this-session: %s",
        status_code)

    return make_response(status_code=status_code)


def hdl_default(session, req_session, request, verify, timeout):
    """
    Handler function for GET/POST/DELETE any other URI

    Raises:
      other: Other zhmcclient exceptions (e.g. ConnectionError).
    """
    url = session.base_url + request.url
    headers = headers_with_target(request.headers, session.actual_bcpii_target)
    # The session ID is only a placeholder; BCPII authenticates via UID/JWT.
    headers.pop("X-API-Session", None)
    return req_session.request(
        method=request.method, url=url, headers=headers, data=request.data,
        verify=verify, timeout=timeout)


GET_HANDLERS = {
}

POST_HANDLERS = {
    "^/api/sessions$": hdl_post_logon,
}

DELETE_HANDLERS = {
    "^/api/sessions/this-session$": hdl_delete_session,
}


def headers_with_target(headers, bcpii_target):
    """
    Return the input headers plus the "X-API-Target-Name" header with the
    specified BCPII target.
    """
    headers_ = dict(headers)
    if bcpii_target:
        headers_["X-API-Target-Name"] = bcpii_target
    return headers_


def get_handler_func(uri, func_dict, default_func):
    """
    Return the handler function for the specified URI, or default_func if the
    URI has no specific handler function.
    """
    for uri_pattern, func in func_dict.items():
        if re.match(uri_pattern, uri):
            return func
    return default_func


def make_response(
    status_code: int = 200, *, body: bytes = b"",
    headers: dict[str, str] | None = None, request: Request | None = None,
) -> Response:
    # pylint: disable=unsupported-binary-operation
    """
    Create and return a requests.Response object.
    """
    response = Response()
    response.status_code = status_code
    # pylint: disable=protected-access
    # The .get() is a dict lookup, not an HTTP request (bandit false positive)
    response.reason = status_codes._codes.get(  # nosec B113
        status_code, ("",))[0].replace("_", " ").title()
    response.headers = CaseInsensitiveDict(headers or {})
    response.raw = io.BytesIO(body)
    response.encoding = "utf-8"
    if request is not None:
        response.request = request
        response.url = request.url
    return response


def error_response(exc):
    """
    Return a requests.Response object for a WSAPIErrorResponse exception.
    """
    body_bytes = json.dumps(
        exc.as_response_body(), ensure_ascii=False,
        allow_nan=False).encode("utf-8")
    return make_response(
        status_code=exc.status_code, body=body_bytes,
        headers={"Content-Type": "application/json"})


class BCPIITransport(Transport):
    """
    A transport session for HMCs accessed via BCPII.
    """

    def __init__(self, session):
        super().__init__(session)
        self._req_session = UnixRequestSession()

    def get(self, request, *, verify, timeout):
        """
        Perform the GET HTTP method.
        """
        func = get_handler_func(request.url, GET_HANDLERS, hdl_default)
        try:
            resp = func(self._session, self._req_session, request,
                        verify=verify, timeout=timeout)
        except WSAPIErrorResponse as exc:
            resp = error_response(exc)
        return resp

    def post(self, request, *, verify, timeout):
        """
        Perform the POST HTTP method.
        """
        func = get_handler_func(request.url, POST_HANDLERS, hdl_default)
        try:
            resp = func(self._session, self._req_session, request,
                        verify=verify, timeout=timeout)
        except WSAPIErrorResponse as exc:
            resp = error_response(exc)
        return resp

    def delete(self, request, *, verify, timeout):
        """
        Perform the DELETE HTTP method.
        """
        func = get_handler_func(request.url, DELETE_HANDLERS, hdl_default)
        try:
            resp = func(self._session, self._req_session, request,
                        verify=verify, timeout=timeout)
        except WSAPIErrorResponse as exc:
            resp = error_response(exc)
        return resp
