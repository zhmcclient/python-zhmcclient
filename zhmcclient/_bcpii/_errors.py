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
Error handling.
"""

# Needed for using "|" in type annotations on Python <3.10
from __future__ import annotations

from pydantic import BaseModel, ValidationError
from requests import Request

from ._constants import SESSION_ID


def _body_as_text(data):
    """
    Return the request body data as text suitable for a JSON response body.
    """
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


class WSAPIErrorResponse(Exception):
    """
    Exception that can be raised in the WS-API handling that will be caught
    in the WS-API handling for BCPII and causes a WS-API error response to be
    returned.
    """

    def __init__(
            self, request: Request, *, status_code: int, reason: int,
            message: str | None = None, stack: str | None = None,
            error_details: str | None = None):
        """
        Parameters:

          request (requests.Request): The request object, defining HTTP method,
            URI, query parameters, headers, body of the request.

          status_code (int): HTTP status code for the error response.

          reason (int): Reason code for the error response.

          message (str): Message describing the error, for the error response.
            If `None`, no message item is created in the WS-API error response.

          stack (str): Internal HMC diagnostic information for the error.
            If `None`, no stack item is created in the WS-API error response.

          error_details (dict): A nested object that provides additional
            operation-specific error information.
            If `None`, no error-details item is created in the WS-API error
            response.
        """
        self._request = request
        self._status_code = status_code
        self._reason = reason
        self._message = message  # Optional
        self._stack = stack  # Optional
        self._error_details = error_details  # Optional

    @property
    def status_code(self):
        """int: HTTP status code for the error response."""
        return self._status_code

    def as_response_body(self):
        """
        Return a WS-API error response body from this exception.

        Returns:
          dict: WS-API error response body, as a dict.
        """
        response_body = {
            "request-method": self._request.method,
            "request-uri": self._request.url,
            "request-query-parms": self._request.params,
            "request-headers": self._request.headers,
            "request-body": _body_as_text(self._request.data),
            "request-authenticated-as": None,
            "http-status": self._status_code,
            "reason": self._reason,
        }
        if self._message:
            response_body["message"] = self._message
        if self._stack:
            response_body["stack"] = self._stack
        if self._error_details:
            response_body["error-details"] = self._error_details
        return response_body


def check_session_header(request: Request, session_id: str):
    """
    Check that the "X-API-Session" request header is present and its session
    ID is valid.
    """
    if not session_id:
        raise WSAPIErrorResponse(
            request=request, status_code=400, reason=2,
            message="A required request header is missing: 'X-API-Session'")

    if session_id != SESSION_ID:
        raise WSAPIErrorResponse(
            request=request, status_code=403, reason=5,
            message=f"Invalid session ID: {session_id!r}")


def check_no_session_header(request: Request):
    """
    Check that the "X-API-Session" request header is not present.
    """
    if "X-API-Session" in request.headers:
        # TODO: There is no reason code for non-permitted header fields
        raise WSAPIErrorResponse(
            request=request, status_code=400, reason=2,
            message="This operation does not support the 'X-API-Session' "
            "request header")


def check_no_body(request: Request):
    """
    Check that the request has no body.
    """
    if request.data:
        raise WSAPIErrorResponse(
            request=request, status_code=400, reason=4,
            message="This operation does not support a request body")


def check_no_query_params(request: Request):
    """
    Check that the URI has no query parameters.
    """
    if request.params:
        raise WSAPIErrorResponse(
            request=request, status_code=400, reason=14,
            message="This operation does not support query parameters")


def check_request_model(request: Request, model: BaseModel):
    """
    Check the request body against a Pydantic model.

    Parameters:
      request_body (dict): The request body to be checked, as a dict.
      model (BaseModel): The Pydantic model to be checked against.
    """
    if request.data is not None:
        try:
            model.model_validate_json(request.data)
        except ValidationError as exc:
            raise WSAPIErrorResponse(
                request=request, status_code=400, reason=14,
                message=f"Invalid request body: {exc}")
