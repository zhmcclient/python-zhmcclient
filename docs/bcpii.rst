.. Copyright 2026 IBM Corp. All Rights Reserved.
..
.. Licensed under the Apache License, Version 2.0 (the "License");
.. you may not use this file except in compliance with the License.
.. You may obtain a copy of the License at
..
..    http://www.apache.org/licenses/LICENSE-2.0
..
.. Unless required by applicable law or agreed to in writing, software
.. distributed under the License is distributed on an "AS IS" BASIS,
.. WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
.. See the License for the specific language governing permissions and
.. limitations under the License.
..

.. _`BCPII support`:

BCPII support
=============

The zhmcclient package supports communicating with an HMC through the BCPII V2
API of an LPAR. This allows local communication with the managing HMCs without
having to go through a network adapter that connects the LPAR with the
management network of the HMCs.

Using the BCPII support requires that the Z system that runs the zhmcclient
application is a z16 or higher, and that a targeted HMC has at least version
2.17.0.

The following diagram shows a Python application using the zhmcclient library.
In normal colors it shows the access path via BCPII, and in greyed-out colors
it shows the access path via a network adapter. Note that the network access
path is not needed to be set up when using BCPII; it is just shown in the
diagram for completeness:

.. image:: images/bcpii.svg

The ``NetworkTransport`` and ``BCPIITransport`` layers shown in the diagram
are internal components of the zhmcclient package. They use the underlying
``requests`` and ``requests_unixsocket`` communication libraries, respectively,
for communicating with their targets. Note that the ``requests_unixsocket``
library is provided by the
`requests-unixsocket2 <https://pypi.org/project/requests-unixsocket2/>`_
package on Pypi.

The BCPII demon component is part of the
`s390-tools <https://github.com/ibm-s390-linux/s390-tools>`_ package for Linux
on Z (**TODO: Work out targeted package version**).

The SCLP device driver is part of the Linux kernel on Z
(**TODO: Work out targeted kernel version**).

Specifying a BCPII target
-------------------------

The Python application using the zhmcclient can specify network based HMCs
or BCPII based HMCs via the ``host`` input parameter of
:class:`zhmcclient.Session` using the following formats:

* a short or fully qualified DNS hostname, for network access.
* an IPv4 address, for network access.
* an IPv6 address, for network access.
* ``bcpii:first`` - for BCPII access to the first available HMC.
* ``bcpii:<target>`` - for BCPII access to the specified HMC or SE, where
  ``<target>`` is the BCPII target name.

When specifying multiple redundant HMCs, they must all be network based or
BCPII based, but you cannot mix network and BCPII access.

When specifying ``bcpii:first``, the ``BCPIITransport`` layer performs the
"List Targetable HMCs" operation in its implementation of the "Logon" operation
and uses the first HMC target returned.

Authentication with BCPII
-------------------------

When using BCPII, the user identity is not determined by the ``username`` input
parameter of :class:`zhmcclient.Session`, but by the effective UID of the
process running the Python application that uses the zhmcclient. The BCPII demon
looks up the username that belongs to that UID in the local Linux system and
generates a Java Web Token (JWT) for that username for authenticating with the
targeted HMC or SE. The targeted HMC or SE then verifies whether that username
has been authorized for BCPII.

This means that the ``username`` and ``password`` input parameters of
:class:`zhmcclient.Session` are ignored when targeting an SE or HMC via BCPII.

Note that targeting an SE via BCPII is supported if you know its BCPII target
name, but the idea is really to target HMCs in order to have all functionality
the HMC provides.

WS-API compatibility when using BCPII
-------------------------------------

The ``BCPIITransport`` layer attempts to bridge some differences between the
BCPII API and the HMC WS-API. For example, it implements the "Logon" and
"Logoff" operations, for compatibility. Any identity or authentication
related input parameter of the "Logon" operation (such as ``username``,
``password`` but also MFA related parameters) are ignored, and the session ID
that is returned by the "Logon" operation is the fixed value "uid" to indicate
that the actual authentication is based on the effective UID of the process.

Any subsequent operations ignore that session ID and will authenticate via UID
and JWT.

The following functionality known from the network based WS-API is not supported
when the zhmcclient targets a HMC via BCPII:

* The metrics functionality (see :ref:`Metrics`).
* WebSocket based OS console functionality (see
  :ref:`Using WebSocket to access OS console` and :ref:`OSConsole`).
* Notifications of any kind (see :ref:`AutoUpdater` and :ref:`Notifications`).
  (**TODO: Add support for BCPII notifications based on event names**)
* Not all HMC operations are supported via BCPII. For details, see
  "Appendix A. Base Control Program internal interface (BCPii)" in the
  :term:`HMC API` book.

BCPII Configuration
-------------------

There is a number of BCPII specific configuration parameters that can be
specified in the ``bcpii_config`` input parameter of :class:`zhmcclient.Session`.
That parameter is optional, and when not specified or not specified with all
of its properties, the defaults in the following description will be used:

.. autoclass:: zhmcclient.BCPIIConfig
   :members:
   :exclude-members: __post_init__, update_from_json, as_json
