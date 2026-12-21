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
End2end tests for Storage Paths (on CPCs in DPM mode).

These tests exercise the list, get-properties, update-properties, create, and
delete operations on StoragePath element resources nested inside Storage Control
Units.  They do not permanently modify any existing resources.
"""


import contextlib
import uuid

from requests.packages import urllib3
import zhmcclient
from .utils import skip_warn, pick_test_resources

urllib3.disable_warnings()

# Properties in minimalistic StoragePath objects returned by list()
PATH_MINIMAL_PROPS = ['element-uri']

# Properties expected on a fully-retrieved StoragePath
PATH_FULL_PROPS = [
    'element-uri',
    'element-id',
    'class',
    'parent',
    'adapter-port-uri',
]

# Properties that legitimately change between two retrievals
PATH_VOLATILE_PROPS = []

# Ports of the temporary storage switch that are added as connection endpoints
# of the storage subsystem. The temporary path is created on the first one and
# updated to the second one.
SWITCH_ENDPOINT_PORTS = ['00', '01']


def _first_cu_with_paths(hmc_session, min_paths=1):
    """
    Return *(console, cu, path_list)* for the first Storage Control Unit that
    has at least *min_paths* storage paths, or ``None`` if none is found.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    cu_list = console.storage_control_units.list()
    for cu in cu_list:
        cu.pull_full_properties()
        path_list = cu.storage_paths.list(full_properties=True)
        if len(path_list) >= min_paths:
            return console, cu, path_list
    return None


def _pick_cu_for_path_create(cu_list):
    """
    Pick a Storage Control Unit that already has at least one and fewer than 8
    storage paths, so that one more path can be created on it.

    Returns:
      tuple(StorageControlUnit, str): The CU and the adapter-port-uri of its
      first path; or (None, None) if there is no such CU.
    """
    if not cu_list:
        return None, None
    for cu in pick_test_resources(cu_list):
        cu.pull_full_properties()
        path_list = cu.storage_paths.list(full_properties=True)
        if not path_list or len(path_list) >= 8:
            continue
        return cu, path_list[0].properties.get('adapter-port-uri')
    return None, None


def _try_cleanup(test_logger, what, func, *args):
    """Run a cleanup function; log (but do not raise) HTTP errors."""
    try:
        func(*args)
        test_logger.info(f"Cleanup: {what}")
    except zhmcclient.HTTPError as exc:
        test_logger.info(f"Cleanup failed: {what}: {exc}")


@contextlib.contextmanager
def _temp_cu(client, console, test_logger, switch=None):
    """
    Context manager that sets up a temporary Storage Control Unit without any
    storage paths, and removes everything it created when the context exits.

    It does the following:

    1. Finds a configured FICON adapter port in a CPC in DPM mode.
    2. Uses the first existing storage subsystem; if there is none, defines a
       temporary one.
    3. Adds a connection endpoint to the subsystem, unless it already has it.
       The endpoint is the adapter, or the ports in SWITCH_ENDPOINT_PORTS of
       the specified storage switch if *switch* is not None. The HMC does not
       allow adapter endpoints when storage fabrics are defined, so a switch
       is needed whenever a fabric exists. A storage path with an exit switch
       needs a connection endpoint between the subsystem and that switch.
    4. Defines a storage control unit in the subsystem.

    On exit, in reverse order: the control unit is undefined (which also
    removes any remaining paths), the connection endpoint is removed if it was
    added here, and the subsystem is undefined if it was defined here.
    Pre-existing resources are left unchanged.

    Parameters:
      switch (StorageSwitch or None): Storage switch to use as the connection
        endpoint instead of the adapter.

    Yields:
      tuple(StorageControlUnit, str): The CU and the adapter-port-uri of the
      FICON adapter port to use for creating a path on it.
    """
    adapter = None
    port_uri = None
    for cpc in client.cpcs.list(filter_args={'dpm-enabled': True}):
        for ad in cpc.adapters.list(full_properties=True):
            if (ad.get_property('adapter-family') == 'ficon'
                    and ad.get_property('type') != 'not-configured'):
                ports = ad.ports.list()
                if ports:
                    adapter, port_uri = ad, ports[0].uri
                    break
        if adapter:
            break
    if adapter is None:
        skip_warn("No configured FICON adapter with a port found in a CPC in "
                  "DPM mode; cannot set up a temporary Storage Control Unit")

    ss = None
    ss_defined = False
    added_endpoints = []
    cu = None
    try:
        subsystems = console.storage_subsystems.list()
        if subsystems:
            ss = subsystems[0]
        else:
            sites = console.storage_sites.list()
            if not sites:
                skip_warn("No Storage Site found; cannot define a temporary "
                          "Storage Subsystem")
            ss = console.storage_subsystems.define({
                'name': f"zhmcclient-e2e-{uuid.uuid4().hex[:8]}",
                'storage-site-uri': sites[0].uri,
            })
            ss_defined = True
            test_logger.info(f"Defined temporary subsystem {ss.uri!r}")
        ss.pull_full_properties()

        # The endpoints are the switch ports in SWITCH_ENDPOINT_PORTS (with a
        # port ID), or the adapter (without).
        if switch is not None:
            wanted = [(switch.uri, pid) for pid in SWITCH_ENDPOINT_PORTS]
        else:
            wanted = [(adapter.uri, None)]
        existing = {
            (ep.get('endpoint-uri'), ep.get('port-id'))
            for ep in ss.properties.get('connection-endpoints', [])}
        for endpoint in wanted:
            if endpoint not in existing:
                ss.add_connection_endpoint(*endpoint)
                added_endpoints.append(endpoint)
                test_logger.info(
                    f"Added connection endpoint {endpoint!r} to {ss.uri!r}")

        used = {c.properties.get('logical-address')
                for c in console.storage_control_units.list(
                    filter_args={'parent': ss.uri}, full_properties=True)}
        logical_addr = next(
            (f"{i:02x}" for i in range(0xe0, 0x100) if f"{i:02x}" not in used),
            None)
        if logical_addr is None:
            skip_warn("No free logical address (e0-ff) for a temporary "
                      "Storage Control Unit")
        result = client.session.post(
            ss.uri + '/operations/define-storage-control-unit',
            body={'logical-address': logical_addr})
        cu = console.storage_control_units.resource_object(
            result['object-uri'])
        cu.pull_full_properties()
        test_logger.info(
            f"Defined temporary control unit {cu.uri!r} "
            f"(logical address {logical_addr!r})")

        yield cu, port_uri

    finally:
        if cu is not None:
            _try_cleanup(test_logger, f"undefine control unit {cu.uri!r}",
                         cu.undefine)
        for endpoint in reversed(added_endpoints):
            _try_cleanup(
                test_logger, f"remove endpoint {endpoint!r}",
                ss.remove_connection_endpoint, *endpoint)
        if ss_defined:
            _try_cleanup(test_logger, f"undefine subsystem {ss.uri!r}",
                         ss.undefine)


@contextlib.contextmanager
def _temp_port_link(client, test_logger, port_uri, switch):
    """
    Context manager that sets the 'connection-endpoint-uri' property of a
    storage port to a storage switch, and restores the original value when the
    context exits.

    A storage path with an exit switch requires a connection between its
    adapter port and a storage switch.
    """
    original = client.session.get(port_uri).get('connection-endpoint-uri')
    client.session.post(port_uri, body={'connection-endpoint-uri': switch.uri})
    test_logger.info(f"Linked port {port_uri!r} to switch {switch.uri!r}")
    try:
        yield
    finally:
        _try_cleanup(
            test_logger, f"restore connection endpoint of port {port_uri!r}",
            client.session.post, port_uri,
            None, {'connection-endpoint-uri': original})


@contextlib.contextmanager
def _temp_switch(client, console, test_logger):
    """
    Context manager that sets up a temporary Storage Fabric with one Storage
    Switch in it, and removes both when the context exits.

    The fabric is created for the first CPC in DPM mode, and the switch is
    defined in the first Storage Site.

    Yields:
      StorageSwitch: The temporary storage switch.
    """
    cpcs = client.cpcs.list(filter_args={'dpm-enabled': True})
    if not cpcs:
        skip_warn("No CPC in DPM mode found; cannot create a temporary "
                  "Storage Fabric")
    sites = console.storage_sites.list()
    if not sites:
        skip_warn("No Storage Site found; cannot define a temporary "
                  "Storage Switch")

    fabric = None
    switch = None
    try:
        fabric = console.storage_fabrics.create({
            'name': f"zhmcclient-e2e-{uuid.uuid4().hex[:8]}",
            'cpc-uri': cpcs[0].uri,
        })
        test_logger.info(f"Created temporary fabric {fabric.uri!r}")
        switch = console.storage_switches.define({
            'domain-id': 'ee',  # valid range on the HMC is 0x01 to 0xef
            'storage-fabric-uri': fabric.uri,
            'storage-site-uri': sites[0].uri,
        })
        test_logger.info(f"Defined temporary switch {switch.uri!r}")

        yield switch

    finally:
        if switch is not None:
            _try_cleanup(test_logger, f"undefine switch {switch.uri!r}",
                         switch.undefine)
        if fabric is not None:
            _try_cleanup(test_logger, f"delete fabric {fabric.uri!r}",
                         fabric.delete)


# ── list() ────────────────────────────────────────────────────────────────────

def test_path_list(test_logger, hmc_session):
    """
    Test StoragePathManager.list() returns StoragePath objects.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list()
        test_logger.info(
            f"CU {cu.name!r}: {len(path_list)} path(s) from list()")
        for path in path_list:
            assert isinstance(path, zhmcclient.StoragePath), (
                f"Expected StoragePath, got {type(path)!r}")


def test_path_list_full_properties(hmc_session):
    """
    Test StoragePathManager.list(full_properties=True) returns paths with all
    expected properties.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list(full_properties=True)
        for path in path_list:
            for prop in PATH_FULL_PROPS:
                assert prop in path.properties, (
                    f"Expected property {prop!r} missing from storage path "
                    f"{path.uri!r} on CU {cu.name!r}")
            assert path.properties['class'] == 'storage-path', (
                f"Unexpected class {path.properties['class']!r} for "
                f"storage path {path.uri!r}")


# ── pull_full_properties() ────────────────────────────────────────────────────

def test_path_pull_full_properties(hmc_session):
    """
    Test StoragePath.pull_full_properties() populates all expected properties.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    found_path = False
    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list()
        if not path_list:
            continue
        found_path = True
        path = path_list[0]
        path.pull_full_properties()
        for prop in PATH_FULL_PROPS:
            assert prop in path.properties, (
                f"Expected property {prop!r} missing after "
                f"pull_full_properties on path {path.uri!r} "
                f"of CU {cu.name!r}")
        break

    if not found_path:
        skip_warn(
            f"No Storage Control Unit on HMC {hd.host} has any storage paths")


# ── class and parent properties ───────────────────────────────────────────────

def test_path_class_property(hmc_session):
    """
    Test that the 'class' property of a StoragePath is 'storage-path'.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    found_path = False
    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list(full_properties=True)
        if not path_list:
            continue
        found_path = True
        for path in path_list:
            assert path.properties.get('class') == 'storage-path', (
                f"Unexpected class {path.properties.get('class')!r} for "
                f"storage path {path.uri!r}")
        break

    if not found_path:
        skip_warn(
            f"No Storage Control Unit on HMC {hd.host} has any storage paths")


def test_path_parent_property(hmc_session):
    """
    Test that the 'parent' property of a StoragePath points to its CU URI.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    found_path = False
    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list(full_properties=True)
        if not path_list:
            continue
        found_path = True
        for path in path_list:
            assert path.properties.get('parent') == cu.uri, (
                f"Expected parent {cu.uri!r}, got "
                f"{path.properties.get('parent')!r} for path {path.uri!r}")
        break

    if not found_path:
        skip_warn(
            f"No Storage Control Unit on HMC {hd.host} has any storage paths")


# ── adapter-port-uri ──────────────────────────────────────────────────────────

def test_path_adapter_port_uri(hmc_session):
    """
    Test that 'adapter-port-uri' is present and points to a valid adapter port.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    found_path = False
    for cu in pick_test_resources(cu_list):
        path_list = cu.storage_paths.list(full_properties=True)
        if not path_list:
            continue
        found_path = True
        for path in path_list:
            port_uri = path.properties.get('adapter-port-uri')
            assert port_uri, (
                f"Missing 'adapter-port-uri' on storage path {path.uri!r} "
                f"of CU {cu.name!r}")
            assert port_uri.startswith('/api/'), (
                f"Unexpected adapter-port-uri format {port_uri!r}")
        break

    if not found_path:
        skip_warn(
            f"No Storage Control Unit on HMC {hd.host} has any storage paths")


# ── Consistency: storage-path-uris on parent CU ───────────────────────────────

def test_path_uris_consistent_with_cu(hmc_session):
    """
    Test that the URIs returned by storage_paths.list() match the parent CU's
    storage-path-uris property.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    cu_list = console.storage_control_units.list()
    if not cu_list:
        skip_warn(f"No Storage Control Units defined on HMC {hd.host}")

    for cu in pick_test_resources(cu_list):
        cu.pull_full_properties()
        expected_uris = set(cu.properties.get('storage-path-uris', []))
        listed_paths = cu.storage_paths.list()
        listed_uris = {p.uri for p in listed_paths}
        assert listed_uris == expected_uris, (
            f"Mismatch between storage-path-uris ({expected_uris!r}) and "
            f"storage_paths.list() URIs ({listed_uris!r}) for CU {cu.name!r}")


# ── update_properties() ───────────────────────────────────────────────────────

def test_path_update_properties(test_logger, hmc_session):
    """
    Test StoragePath.update_properties() - update a writeable property and
    verify the change is persisted, then restore the original value.

    Uses the first path found that has an 'exit-switch-uri' set, so we can
    toggle 'exit-port'.  If no path has a switch, a temporary fabric, switch,
    control unit and path are set up and removed again.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console

    target_path = None
    target_cu = None
    cu_list = console.storage_control_units.list()
    for cu in (pick_test_resources(cu_list) if cu_list else []):
        path_list = cu.storage_paths.list(full_properties=True)
        for path in path_list:
            if path.properties.get('exit-switch-uri'):
                target_path = path
                target_cu = cu
                break
        if target_path:
            break

    # If there is no path with an exit switch, set up a temporary fabric,
    # switch, control unit and path, which are all removed in 'finally'.
    stack = contextlib.ExitStack()
    try:
        temp_setup = target_path is None
        if temp_setup:
            switch = stack.enter_context(
                _temp_switch(client, console, test_logger))
            target_cu, port_uri = stack.enter_context(
                _temp_cu(client, console, test_logger, switch=switch))
            stack.enter_context(
                _temp_port_link(client, test_logger, port_uri, switch))
            target_path = target_cu.storage_paths.create({
                'adapter-port-uri': port_uri,
                'exit-switch-uri': switch.uri,
                'exit-port': SWITCH_ENDPOINT_PORTS[0],
            })
            target_path.pull_full_properties()
            test_logger.info(
                f"Created temporary path {target_path.uri!r} with exit "
                f"switch {switch.uri!r}")

        original_port = target_path.properties.get('exit-port', '')
        # Use a different port value that is unlikely to conflict
        new_port = 'ff' if original_port != 'ff' else 'fe'
        if temp_setup:
            # Only ports with a connection endpoint are valid exit ports
            new_port = SWITCH_ENDPOINT_PORTS[1]

        try:
            target_path.update_properties({'exit-port': new_port})
            assert target_path.properties['exit-port'] == new_port, (
                "Local property not updated by update_properties()")

            target_path.pull_full_properties()
            assert target_path.properties['exit-port'] == new_port, (
                f"HMC property not updated for path {target_path.uri!r} "
                f"of CU {target_cu.name!r}")
            test_logger.info(
                f"Updated exit-port of path {target_path.uri!r} on "
                f"CU {target_cu.name!r}")

        finally:
            try:
                target_path.update_properties({'exit-port': original_port})
                test_logger.info(
                    f"Restored exit-port of path {target_path.uri!r}")
            except zhmcclient.HTTPError as exc:
                test_logger.info(
                    f"Failed to restore exit-port: {exc}")
    finally:
        if temp_setup and target_path is not None:
            # The path must be gone before the port link is restored
            _try_cleanup(test_logger, f"delete path {target_path.uri!r}",
                         target_path.delete)
        stack.close()


# ── create() and delete() ─────────────────────────────────────────────────────

def test_path_create_and_delete(test_logger, hmc_session):
    """
    Test creating a new StoragePath and then deleting it.

    The test looks for a CU that already has at least one path, picks the
    adapter-port-uri from that path, then creates a second path on a different
    adapter port (if available).  If no suitable resources exist the test is
    skipped.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    # Find a CU with at least one existing path (so we know the adapter-port
    # URI pattern) and that has fewer than 8 paths (so we can add one more).
    # If there is none, set up a temporary CU, which is removed in 'finally'.
    stack = contextlib.ExitStack()
    target_cu, ref_port_uri = _pick_cu_for_path_create(
        console.storage_control_units.list())
    if target_cu is None:
        target_cu, ref_port_uri = stack.enter_context(
            _temp_cu(client, console, test_logger))

    new_path = None
    try:
        try:
            new_path = target_cu.storage_paths.create({
                'adapter-port-uri': ref_port_uri,
            })
        except zhmcclient.HTTPError as exc:
            if exc.http_status == 400 and exc.reason == 8:
                skip_warn(
                    f"Duplicate path rejected by HMC {hd.host}; "
                    "skipping create/delete test")
            raise

        assert isinstance(new_path, zhmcclient.StoragePath), (
            f"create() did not return a StoragePath, got {type(new_path)!r}")
        assert new_path.uri.startswith(target_cu.uri + '/storage-paths/'), (
            f"Unexpected path URI {new_path.uri!r}")

        # StoragePathManager.list() uses the parent CU's 'storage-path-uris'
        # property, so refresh the locally cached CU properties first.
        target_cu.pull_full_properties()

        # Verify the new path appears in list()
        path_list_after = target_cu.storage_paths.list()
        uris = {p.uri for p in path_list_after}
        assert new_path.uri in uris, (
            f"Newly created path {new_path.uri!r} not found in list() result")

        # Verify the path URI appears in the parent CU's storage-path-uris
        assert new_path.uri in target_cu.properties['storage-path-uris'], (
            f"Newly created path {new_path.uri!r} not in "
            f"CU storage-path-uris")

        test_logger.info(
            f"Created path {new_path.uri!r} on CU {target_cu.name!r}")

    finally:
        if new_path is not None:
            try:
                new_path.delete()
                test_logger.info(
                    f"Deleted path {new_path.uri!r} on CU {target_cu.name!r}")
            except zhmcclient.HTTPError as exc:
                test_logger.info(
                    f"Failed to delete test path {new_path.uri!r}: {exc}")
        stack.close()


def test_path_delete_removes_from_cu_uris(test_logger, hmc_session):
    """
    Test that deleting a StoragePath removes its URI from the parent CU's
    storage-path-uris property.
    """
    client = zhmcclient.Client(hmc_session)
    console = client.consoles.console
    hd = hmc_session.hmc_definition

    # If there is no suitable CU, set up a temporary one, which is removed in
    # 'finally'.
    stack = contextlib.ExitStack()
    target_cu, ref_port_uri = _pick_cu_for_path_create(
        console.storage_control_units.list())
    if target_cu is None:
        target_cu, ref_port_uri = stack.enter_context(
            _temp_cu(client, console, test_logger))

    new_path = None
    try:
        try:
            new_path = target_cu.storage_paths.create({
                'adapter-port-uri': ref_port_uri,
            })
        except zhmcclient.HTTPError as exc:
            if exc.http_status == 400 and exc.reason == 8:
                skip_warn(
                    f"Duplicate path rejected on HMC {hd.host}; skipping test")
            raise

        path_uri = new_path.uri
        new_path.delete()
        new_path = None  # do not attempt cleanup again in finally

        target_cu.pull_full_properties()
        assert path_uri not in target_cu.properties['storage-path-uris'], (
            f"Deleted path {path_uri!r} still present in "
            f"CU storage-path-uris after delete")
        test_logger.info(
            f"Verified deletion of {path_uri!r} from CU {target_cu.name!r}")

    finally:
        if new_path is not None:
            try:
                new_path.delete()
            except zhmcclient.HTTPError as exc:
                test_logger.info(
                    f"Failed to cleanup test path {new_path.uri!r}: {exc}")
        stack.close()
