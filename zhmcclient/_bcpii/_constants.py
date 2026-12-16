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
Constants for the BCPII support.
"""

# Number of seconds the httpx component in the WS-API proxy server keeps idle
# connections in its connection pool. This value should be longer than the
# idle timeout of the BCPII demon.
BCPII_KEEPALIVE_TIMEOUT = 5

# Maximum time in seconds to establish a new connection to the BCPII demon.
# Using UDS that should be instantaneous. If the BCPII demon's listen queue is
# full or the BCPII demon is not accepting connections, this connections can
# take longer. This timeout applies only when a new connection is opened, not
# when a pooled idle connection is reused.
# When the connect timeout is exceeded, the httpx component raises
# httpx.ConnectTimeout.
# TODO: The httpx.ConnectTimeout is not yet handled. Test and handle.
BCPII_CONNECT_TIMEOUT = 5

# Maximum time in seconds to wait for each chunk of data to be read from the
# BCPII demon.
# If no data arrives within this time, the httpx component raises
# httpx.ReadTimeout.
# TODO: The httpx.ReadTimeout is not yet handled. Test and handle.
BCPII_READ_CHUNK_TIMEOUT = 60

# Maximum time in seconds to wait for sending each chunk of the request to the
# BCPII demon (that is, for the socket to accept the data). With a small body
# and a healthy backend this never matters.
# If this timeout is exceeded, the httpx component raises httpx.WriteTimeout.
# TODO: The httpx.WriteTimeout is not yet handled. Test and handle.
BCPII_WRITE_CHUNK_TIMEOUT = 30

# Fixed session ID returned by the "Logon" operation.
SESSION_ID = "uid"

# URI path prefix under which the BCPII demon serves the BCPII API.
BCPII_API_PREFIX = "/request"
