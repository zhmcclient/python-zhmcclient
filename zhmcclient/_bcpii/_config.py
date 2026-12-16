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
A configuration class for the BCPII support that can be used by zhmcclient
users to override the defaults, as well as the config defaults.
"""

import sys
import json
from dataclasses import dataclass, fields

__all__ = ["BCPIIConfig"]


class ParameterError(Exception):
    """
    Indicates an error in the command line parameters of the WS-API proxy
    program.
    """
    pass


# Default socket path used by the BCPII demon.
# Note: The actual socket path used by the BCPII demon can be configured either
# in its config file (when listen.type = "unix") or in its systemd service
# configuration (when listen.type = "external"). The default installation of
# the BCPII demon uses this default socket path.
if sys.platform == 'darwin':
    # macOS has no /run directory. This default is only for testing with a
    # mock BCPII demon (the real BCPII demon runs on Linux on Z).
    DEFAULT_BCPII_SOCKET_PATH = "/tmp/bcpiid.sock"  # nosec B108
else:
    DEFAULT_BCPII_SOCKET_PATH = "/run/bcpiid.sock"

# Default session ID expirationm time, in seconds
DEFAULT_SESSION_EXPIRATION_TIME = 10 * 3600

# Default BCPII operation timeout, in seconds
DEFAULT_BCPII_OPERATION_TIMEOUT = 300


@dataclass
class BCPIIConfig:
    """
    The configuration of the BCPII support in the zhmcclient.

    An object of this class can be provided with the ``bcpii_config`` input
    parameter of :class:`zhmcclient.Session`. If this parameter is not
    provided or provided as `None`, all config parameters take on their
    default values. If an object of this class is provided for that parameter,
    any of its properties that are not set will take on their default values.

    Example:

    .. code-block:: python

        bcpii_config = zhmcclient.BCPIIConfig(
            bcpii_socket_path="..."
            # any other config properties take on their default values
        )

        session = zhmcclient.Session(..., bcpii_config=bcpii_config)

    The config properties of this class are:
    """

    bcpii_socket_path: str = DEFAULT_BCPII_SOCKET_PATH
    """
    Socket path used by the BCPII demon.

    On macOS, the default will be "/tmp/bcpiid.sock" (for testing). Elsewhere,
    the default will be "/run/bcpiid.sock".

    This value needs to match the socket path used by the BCPII demon provided
    by the s390-tools package.
    """

    session_expiration_time: int = DEFAULT_SESSION_EXPIRATION_TIME
    """
    Time in seconds for expiring a session ID provided by the BCPII support.
    """

    bcpii_operation_timeout: int = DEFAULT_BCPII_OPERATION_TIMEOUT
    """
    Timeout in seconds for completing operations at the BCPII demon.
    """

    def update_from_json(self, json_str: str) -> None:
        """
        Update this config object from a JSON configuration object that has
        properties named after the dataclass attributes of this class.

        Parameters:
          json_str (str): JSON configuration object, as a string. May be None.

        Raises:
          ParameterError: An issue with the JSON configuration object.
        """
        if json_str:
            config_dict = json.loads(json_str)
            field_names = {f.name for f in fields(self)}
            for name, value in config_dict.items():
                if name not in field_names:
                    raise ParameterError(
                        f"{name!r} is not a valid config property")
                setattr(self, name, value)

    def as_json(self) -> str:
        """
        Return this config object as a JSON string.

        Returns:
          str: JSON configuration object, as a string.
        """
        config_dict = {}
        for f in fields(self):
            config_dict[f.name] = getattr(self, f.name)
        json_str = json.dumps(config_dict)
        return json_str

    def __post_init__(self) -> None:
        # Check validity of config parameters.
        pass


# The singleton config object
CONFIG = BCPIIConfig()
