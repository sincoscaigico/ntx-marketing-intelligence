"""Offline Docker evidence contract for a future trusted operational orchestrator.

Snapshot validation checks consistency, not provenance. A caller-created dict or
dataclass is NEVER independently verified evidence and cannot authorize sockets.
The application runtime deliberately does not import Docker or mount its socket.
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from typing import NoReturn, Protocol

from app.core.db_preconnect import OperationScope, PreconnectSafetyError


@dataclass(frozen=True)
class DockerTargetExpectation:
    # Non-default required fields must come from fresh, trusted operator config.
    engine_id: str
    network_id: str
    image_id: str
    context: str = "desktop-linux"
    project: str = "mip_clean_demo"
    container_id: str = "295de720e34173e096d5a8932109e54d56dd45eb858b952f025d6992c9b8ae88"
    service: str = "postgres"
    image_tag: str = "postgres:16.16"
    network_name: str = "mip_clean_demo_mip_internal"
    volume_name: str = "mip_clean_demo_mip_pgdata"
    service_dns: str = "postgres"
    port: int = 5432


@dataclass(frozen=True)
class DockerInspectionSnapshot:
    """Untrusted parsed inspect results, never an authorization token."""

    context: str
    engine_id: str
    engine_version: str
    project: str
    container_id: str
    service: str
    image_tag: str
    image_id: str
    running: bool
    healthy: bool
    network_name: str
    network_id: str
    network_project: str
    network_internal: bool
    container_ip: str
    resolved_service_ips: tuple[str, ...]
    service_dns: str
    network_aliases: tuple[str, ...]
    volume_name: str
    volume_project: str
    data_mount_type: str
    data_mount_destination: str
    bootstrap_secret_readonly: bool
    published_ports: tuple[str, ...]
    expected_host: str
    expected_port: int


class TrustedDockerInspector(Protocol):
    """Future host-side adapter, NOT a method an application container must call.

    Implementation must use an operator-authenticated Docker transport, collect
    full container/network/volume/image inspect on the same Engine/context,
    resolve DNS in the intended caller network, record collection time, and
    recheck identities immediately before opening a pinned destination. A JSON
    file or caller dictionary is not an implementation of that trust boundary.
    """

    def collect(self, expectation: DockerTargetExpectation) -> DockerInspectionSnapshot: ...


@dataclass(frozen=True)
class DockerTargetAssessment:
    """Structural result only. Must not be used as an operational capability."""

    container_ip: str

    @property
    def independently_verified(self) -> bool:
        """Compatibility label, never caller-settable and never authorization."""
        return False


def assess_docker_snapshot(
    snapshot: DockerInspectionSnapshot, expectation: DockerTargetExpectation,
    *, scope: OperationScope | str,
) -> DockerTargetAssessment:
    """Validate synthetic/future inspect data offline without certifying its origin."""
    def refuse() -> NoReturn:
        raise PreconnectSafetyError("Docker target evidence rejected; verify trusted inspection metadata.")

    try:
        operation = OperationScope(scope)
    except (ValueError, TypeError):
        refuse()
    if operation == OperationScope.RUNTIME:
        refuse()  # Runtime never requires a Docker inspection dependency.
    if type(snapshot) is not DockerInspectionSnapshot or type(expectation) is not DockerTargetExpectation:
        refuse()
    if (not expectation.engine_id or not re.fullmatch(r"[a-f0-9]{64}", expectation.network_id)
            or not re.fullmatch(r"[a-f0-9]{64}", expectation.container_id)):
        refuse()
    pairs = (
        (snapshot.context, expectation.context),
        (snapshot.engine_id, expectation.engine_id),
        (snapshot.project, expectation.project),
        (snapshot.container_id, expectation.container_id),
        (snapshot.service, expectation.service),
        (snapshot.image_tag, expectation.image_tag),
        (snapshot.image_id, expectation.image_id),
        (snapshot.network_name, expectation.network_name),
        (snapshot.network_id, expectation.network_id),
        (snapshot.network_project, expectation.project),
        (snapshot.service_dns, expectation.service_dns),
        (snapshot.volume_name, expectation.volume_name),
        (snapshot.volume_project, expectation.project),
        (snapshot.data_mount_type, "volume"),
        (snapshot.data_mount_destination, "/var/lib/postgresql/data"),
        (snapshot.expected_host, expectation.service_dns),
        (snapshot.expected_port, expectation.port),
    )
    if any(actual != expected for actual, expected in pairs):
        refuse()
    if (snapshot.running is not True or snapshot.healthy is not True
            or snapshot.network_internal is not True or snapshot.bootstrap_secret_readonly is not True
            or snapshot.published_ports or expectation.service_dns not in snapshot.network_aliases
            or not snapshot.engine_version
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", snapshot.image_id)):
        refuse()
    try:
        address = ipaddress.ip_address(snapshot.container_ip)
        resolved = tuple(ipaddress.ip_address(ip) for ip in snapshot.resolved_service_ips)
    except (ValueError, TypeError):
        refuse()
    if (not address.is_private or address.is_loopback or address.is_unspecified
            or address.is_link_local or address.is_multicast or resolved != (address,)):
        refuse()
    return DockerTargetAssessment(snapshot.container_ip)
