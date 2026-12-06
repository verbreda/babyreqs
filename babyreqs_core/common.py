"""Shared constants and data structures for babyreqs.

This module deliberately has no GUI dependencies so it can be used by the
command line interface and by tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


def stringify(value) -> str:
    """Render an arbitrary YAML value as the string used by the grid."""

    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ", ".join(stringify(item) for item in value)
    return str(value)


class Status(str, Enum):
    """The supported requirement lifecycle states."""

    DRAFT = "Draft"
    IN_REVIEW = "In Review"
    ACTIVE = "Active"
    DEFERRED = "Deferred"
    DELETED = "Deleted"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.value

    @classmethod
    def parse(cls, text: str | None) -> "Status | None":
        """Return the matching status (case-insensitive) or ``None``."""

        wanted = (text or "").strip().lower()
        for status in cls:
            if status.value.lower() == wanted:
                return status
        return None

    @property
    def colours(self) -> dict[str, str]:
        return status_colour_spec(self.value)


STATUS_CHOICES = [status.value for status in Status]

# Backwards-compatible alias used by older callers.
STATUSES = STATUS_CHOICES

BASE_COLUMNS = ["id", "title", "reference", "status", "rationale", "notes"]
VIRTUAL_COLUMNS = ["parents", "children"]


class ColumnKind(str, Enum):
    """How a column is edited, rendered and serialised."""

    ID = "id"
    TEXT = "text"
    MARKDOWN = "markdown"
    STATUS = "status"
    RELATION = "relation"
    CUSTOM = "custom"


@dataclass(frozen=True)
class ColumnSpec:
    """Description of one grid column, including its behaviour."""

    name: str
    label: str
    kind: ColumnKind
    editable: bool = True
    multiline: bool = False
    virtual: bool = False

    @property
    def is_markdown(self) -> bool:
        return self.kind is ColumnKind.MARKDOWN

    @property
    def is_relation(self) -> bool:
        return self.kind is ColumnKind.RELATION


_BASE_COLUMN_SPECS = {
    "id": ColumnSpec("id", "ID", ColumnKind.ID, editable=False),
    "title": ColumnSpec("title", "Title", ColumnKind.MARKDOWN, editable=False, multiline=True),
    "reference": ColumnSpec("reference", "Reference", ColumnKind.TEXT),
    "status": ColumnSpec("status", "Status", ColumnKind.STATUS),
    "rationale": ColumnSpec("rationale", "Rationale", ColumnKind.MARKDOWN, editable=False, multiline=True),
    "notes": ColumnSpec("notes", "Notes", ColumnKind.MARKDOWN, editable=False, multiline=True),
    "parents": ColumnSpec("parents", "Parents", ColumnKind.RELATION, editable=False, virtual=True),
    "children": ColumnSpec("children", "Children", ColumnKind.RELATION, editable=False, virtual=True),
}


def column_spec(name: str) -> ColumnSpec:
    """Return the spec for ``name``; unknown names become custom text columns."""

    spec = _BASE_COLUMN_SPECS.get(name)
    if spec is not None:
        return spec
    return ColumnSpec(name, name.replace("_", " ").title(), ColumnKind.CUSTOM)


def column_specs(names: list[str]) -> list[ColumnSpec]:
    return [column_spec(name) for name in names]
# Base columns plus derived relationship keys. ``children`` is never stored as a
# top-level field, but it can appear in hand-written/legacy YAML; treating it as
# a custom column would create a duplicate "children" column in the GUI.
KNOWN_META_KEYS = set(BASE_COLUMNS) | set(VIRTUAL_COLUMNS)

# Canonical requirement files mirror the requirement id (``REQ-0001.yaml``).
# The underscore form (``REQ_001.yaml``) is still accepted for legacy repos.
REQUIREMENT_ID_PREFIX = "REQ-"
REQUIREMENT_FILE_PREFIX = "REQ_"
REQUIREMENT_FILE_SUFFIX = ".yaml"

# Optional title-page metadata stored in the repository root.
TITLE_FILE_NAMES = {"title.yaml", "title.yml"}

STATUS_COLOURS = {
    "Draft": {
        "row": "#FFF8E6",
        "status_bg": "#FFE0B2",
        "status_fg": "#6D3B00",
        "tree": "#8A4B00",
    },
    "In Review": {
        "row": "#F6EFFF",
        "status_bg": "#E1D5F5",
        "status_fg": "#4A2570",
        "tree": "#6A3D9A",
    },
    "Active": {
        "row": "#EAF6EE",
        "status_bg": "#CDEBD5",
        "status_fg": "#14532D",
        "tree": "#1B7F3A",
    },
    "Deferred": {
        "row": "#FFF9DB",
        "status_bg": "#FFF0A8",
        "status_fg": "#6B5300",
        "tree": "#8A6D00",
    },
    "Deleted": {
        "row": "#FDECEA",
        "status_bg": "#F8D2CE",
        "status_fg": "#8C1D18",
        "tree": "#B3261E",
    },
    "Unknown": {
        "row": "#FFFFFF",
        "status_bg": "#EDEDED",
        "status_fg": "#333333",
        "tree": "#555555",
    },
}


def status_colour_spec(status: str) -> dict[str, str]:
    parsed = Status.parse(status)
    return STATUS_COLOURS[parsed.value if parsed else "Unknown"]


_status_colour_spec = status_colour_spec


@dataclass
class RequirementLoadResult:
    rows: list[dict]
    parent_links: set[tuple[str, str]]
    warnings: list[str] = field(default_factory=list)
    custom_columns: list[str] = field(default_factory=list)
    protected_files: set[str] = field(default_factory=set)
    fingerprint: dict[str, tuple[int, int]] = field(default_factory=dict)


@dataclass
class WritePlan:
    """The complete set of filesystem changes for one save operation."""

    writes: dict[str, str] = field(default_factory=dict)
    deletes: set[str] = field(default_factory=set)
    protected_files: set[str] = field(default_factory=set)

    @property
    def paths(self) -> list[str]:
        return sorted(set(self.writes) | self.deletes)


@dataclass
class CommitResult:
    ok: bool
    message: str = ""
    changed: bool = False
    commit_hash: str = ""


@dataclass
class ValidationIssue:
    filename: str
    message: str
    level: str = "error"  # "error" or "warning"

    def __str__(self) -> str:
        return f"{self.filename}: {self.message}"


DEMO_SAMPLE_REQUIREMENTS = [
    # ------------------------------------------------------------------
    # Level 1 - System
    # ------------------------------------------------------------------
    {
        "id": "REQ-0001",
        "title": "**Layer 3 Router / Bridge System Overview**",
        "reference": "IEEE 802.1Q-2022, RFC 1812",
        "status": "Active",
        "rationale": "Defines the top-level scope, architecture and conformance baseline for a combined IEEE 802.1Q Layer 2 bridge and RFC 1812 IPv4 Layer 3 router.\n\n- Establishes the bridging and routing planes\n- Anchors all subsystem and component requirements\n- Provides the traceability root for the demo",
        "notes": "This demo repository models a **four-level deep hierarchy** (System > Subsystem > Feature > Component) with 60+ requirements.\n\nAggregate forwarding capacity: $$C_{fwd} = 120\\,\\text{Mpps}$$\n\n```plantuml\n@startuml\nskinparam backgroundcolor transparent\n[Management Plane] --> [Control Plane]\n[Control Plane] --> [Forwarding Engine]\n[Forwarding Engine] --> [Bridge / VLAN]\n[Forwarding Engine] --> [IPv4 Routing]\n[Bridge / VLAN] --> [Physical Ports]\n[IPv4 Routing] --> [Physical Ports]\n@enduml\n```",
        "owner": "Systems Architecture",
    },

    # ------------------------------------------------------------------
    # Level 2 - Subsystems
    # ------------------------------------------------------------------
    {
        "id": "REQ-0002",
        "title": "**IEEE 802.1Q-2022 Bridging Subsystem**",
        "reference": "IEEE 802.1Q-2022, Clause 5-8",
        "status": "Active",
        "rationale": "Implements standards-compliant Layer 2 bridging, VLAN segmentation and loop prevention for a multi-port enterprise device.",
        "notes": "The bridging subsystem covers VLAN classification, MAC learning, forwarding, filtering and spanning tree. It must interoperate with third-party 802.1Q bridges.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0003",
        "title": "**RFC 1812 IPv4 Routing Subsystem**",
        "reference": "RFC 1812, RFC 791",
        "status": "Active",
        "rationale": "Provides standards-conformant IPv4 forwarding, control-plane routing and error reporting as required for an IP router.",
        "notes": "Implements the mandatory router behaviours of RFC 1812 including forwarding, fragmentation, ICMP generation and security filtering.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0004",
        "title": "**Network Management Subsystem**",
        "reference": "RFC 3411-3418, RFC 6241, RFC 5424",
        "status": "In Review",
        "rationale": "Enables observability, configuration and fault management through standard management protocols.",
        "notes": "Supports SNMPv3, NETCONF/YANG, RESTCONF, syslog and streaming telemetry with role-based access control.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0005",
        "title": "**Security & Access Control Subsystem**",
        "reference": "RFC 2827, NIST SP 800-41, FIPS 140-3",
        "status": "Active",
        "rationale": "Protects the control, management and data planes from unauthorized access and spoofing attacks.",
        "notes": "Applies ingress/egress ACLs, management authentication and cryptographic protections across all planes.",
        "owner": "Security Engineering",
    },
    {
        "id": "REQ-0006",
        "title": "**Hardware Platform Subsystem**",
        "reference": "IEEE 802.3, NEBS GR-63-CORE",
        "status": "Active",
        "rationale": "Defines the physical interfaces, power architecture and environmental envelope of the device.",
        "notes": "Includes copper and optical ports, redundant power supplies and carrier-grade environmental tolerances.",
        "owner": "Hardware Engineering",
    },

    # ------------------------------------------------------------------
    # Level 3 - Features (Bridging)
    # ------------------------------------------------------------------
    {
        "id": "REQ-0007",
        "title": "VLAN & IEEE 802.1Q Tagging",
        "reference": "IEEE 802.1Q-2022, Clause 5.6",
        "status": "Active",
        "rationale": "Segments the bridged domain into isolated broadcast domains using 802.1Q VLAN tags.",
        "notes": "Supports access, trunk and hybrid port modes with per-port VLAN membership and PVID assignment.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0008",
        "title": "Spanning Tree Protocol (RSTP / MSTP)",
        "reference": "IEEE 802.1Q-2022, Clause 13-14",
        "status": "Active",
        "rationale": "Prevents Layer 2 forwarding loops while providing fast reconvergence and per-VLAN topology control.",
        "notes": "Implements 802.1D RSTP and 802.1Q MSTP with multiple spanning tree instances and interoperable BPDUs.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0009",
        "title": "Link Aggregation (IEEE 802.1AX)",
        "reference": "IEEE 802.1AX-2020",
        "status": "Active",
        "rationale": "Increases uplink bandwidth and resiliency by bundling multiple physical links into a single logical link.",
        "notes": "Supports static and LACP (802.3ad) aggregation with configurable hashing and failover.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0010",
        "title": "MAC Learning & Forwarding Database",
        "reference": "IEEE 802.1Q-2022, Clause 8.7",
        "status": "Active",
        "rationale": "Learns source MAC addresses to forward unicast frames only toward the correct egress port.",
        "notes": "Maintains a per-VLAN forwarding database with configurable aging and flooding controls.",
        "owner": "Layer 2 Firmware",
    },

    # Level 3 - Features (Routing)
    {
        "id": "REQ-0011",
        "title": "IPv4 Forwarding & Routing Information Base",
        "reference": "RFC 1812, Section 4",
        "status": "Active",
        "rationale": "Forwards IPv4 datagrams between interfaces using longest-prefix match against the routing table.",
        "notes": "Builds a hardware FIB from the control-plane RIB and supports static and dynamic routing protocols.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0012",
        "title": "ARP & Neighbor Resolution",
        "reference": "RFC 826, RFC 5227",
        "status": "Active",
        "rationale": "Resolves IPv4 next-hop addresses to link-layer MAC addresses for frame encapsulation.",
        "notes": "Maintains a per-interface ARP cache and supports gratuitous and proxy ARP behaviours.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0013",
        "title": "ICMP Processing",
        "reference": "RFC 792, RFC 1812 Section 4.3",
        "status": "Active",
        "rationale": "Reports forwarding errors and reachability information to originating hosts as required by RFC 1812.",
        "notes": "Generates and rate-limits ICMP errors while responding to echo requests destined to local addresses.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0014",
        "title": "IP Fragmentation & Reassembly",
        "reference": "RFC 1812 Section 4.2, RFC 8201",
        "status": "Active",
        "rationale": "Handles datagrams larger than the egress MTU and reassembles inbound fragments where permitted.",
        "notes": "Implements path MTU discovery and safe fragment handling to resist fragmentation-based attacks.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0015",
        "title": "QoS & Differentiated Services",
        "reference": "RFC 2474, IEEE 802.1Q-2022 Clause 8.6",
        "status": "Active",
        "rationale": "Provides predictable latency and bandwidth for latency-sensitive and business-critical traffic.",
        "notes": "Maps 802.1p PCP and DSCP values to internal traffic classes with per-port scheduling and shaping.",
        "owner": "QoS Firmware",
    },

    # Level 3 - Features (Management)
    {
        "id": "REQ-0016",
        "title": "SNMPv3 Management",
        "reference": "RFC 3411-3418",
        "status": "Active",
        "rationale": "Provides standards-based monitoring and configuration through SNMPv3 with authentication and privacy.",
        "notes": "Supports MIB-II, IF-MIB, BRIDGE-MIB and Q-BRIDGE-MIB with USM and VACM security models.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0017",
        "title": "Syslog & Event Logging",
        "reference": "RFC 5424, RFC 5426",
        "status": "Active",
        "rationale": "Captures operational and security events for auditing, troubleshooting and correlation.",
        "notes": "Supports local buffering and remote syslog over UDP, TCP and TLS with severity filtering.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0018",
        "title": "NETCONF/YANG & REST API",
        "reference": "RFC 6241, RFC 7950, RFC 8040",
        "status": "In Review",
        "rationale": "Enables model-driven, transactional configuration and integration with network orchestration systems.",
        "notes": "Exposes YANG-modelled configuration through NETCONF over SSH and a RESTCONF/HTTPS API.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0019",
        "title": "Streaming Telemetry",
        "reference": "gNMI 0.10, RFC 7950",
        "status": "Draft",
        "rationale": "Delivers high-frequency operational data to collectors for analytics and closed-loop automation.",
        "notes": "Supports gNMI subscribe (stream and on-change) for interface, queue and route counters.",
        "owner": "Management Plane",
    },

    # Level 3 - Features (Security)
    {
        "id": "REQ-0020",
        "title": "ACLs & Packet Filtering",
        "reference": "RFC 2827, RFC 1812 Section 5.3",
        "status": "Active",
        "rationale": "Enforces traffic policy and blocks spoofed or unauthorized flows at ingress and egress.",
        "notes": "Applies stateless and stateful ACLs using L2-L4 match fields with hardware-accelerated enforcement.",
        "owner": "Security Engineering",
    },
    {
        "id": "REQ-0021",
        "title": "Authentication & RBAC",
        "reference": "RFC 4253, RFC 8446, ANSI/INCITS 359",
        "status": "Active",
        "rationale": "Ensures only authenticated and authorized administrators can access management functions.",
        "notes": "Supports local and remote (TACACS+/RADIUS) authentication with role-based command authorization.",
        "owner": "Security Engineering",
    },

    # Level 3 - Features (Hardware)
    {
        "id": "REQ-0022",
        "title": "Physical Ethernet Ports",
        "reference": "IEEE 802.3ab, IEEE 802.3ae",
        "status": "Active",
        "rationale": "Provides the physical connectivity for copper access and optical uplink interfaces.",
        "notes": "24x 1G RJ45 access ports plus 4x 10G SFP+ uplink ports with per-port link and activity indication.",
        "owner": "Hardware Engineering",
    },
    {
        "id": "REQ-0023",
        "title": "Power & Redundancy",
        "reference": "IEC 62368-1",
        "status": "Active",
        "rationale": "Ensures continuous operation during a single power supply failure or hot-swap event.",
        "notes": "Dual hot-swappable load-sharing PSUs with automatic failover and per-PSU health monitoring.",
        "owner": "Hardware Engineering",
    },
    {
        "id": "REQ-0024",
        "title": "Environmental Specifications",
        "reference": "NEBS GR-63-CORE, ETSI EN 300 019",
        "status": "Active",
        "rationale": "Guarantees reliable operation across the temperature, humidity and vibration range of enterprise and carrier sites.",
        "notes": "Specifies operating temperature, humidity, altitude, shock and vibration limits for the platform.",
        "owner": "Hardware Engineering",
    },

    # ------------------------------------------------------------------
    # Level 4 - Detailed components (Bridging > VLAN)
    # ------------------------------------------------------------------
    {
        "id": "REQ-0025",
        "title": "VLAN ID Range & PVID Assignment",
        "reference": "IEEE 802.1Q-2022, Clause 5.6",
        "status": "Active",
        "rationale": "Defines the usable VLAN identifier space and default port VLAN behaviour.",
        "notes": "Supports VLAN IDs 1-4094. VLAN 1 is the default PVID. The reserved IDs 0 and 4095 are never forwarded.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0026",
        "title": "QinQ / IEEE 802.1ad Double Tagging",
        "reference": "IEEE 802.1ad-2005",
        "status": "Active",
        "rationale": "Allows service providers to encapsulate customer VLANs inside a provider VLAN tag.",
        "notes": "Supports 0x8100 and 0x88A8 TPIDs with configurable outer-tag insertion on ingress and removal on egress.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0027",
        "title": "VLAN Translation & Ingress Filtering",
        "reference": "IEEE 802.1Q-2022, Clause 6.9",
        "status": "In Review",
        "rationale": "Maps VLAN IDs between network segments and drops frames arriving on incorrect VLANs.",
        "notes": "Per-port translation tables support 1:1 and 1:N remapping; ingress filtering is enabled by default.",
        "owner": "Layer 2 Firmware",
    },

    # Bridging > MSTP
    {
        "id": "REQ-0028",
        "title": "RSTP Convergence & Topology Change",
        "reference": "IEEE 802.1Q-2022, Clause 13",
        "status": "Active",
        "rationale": "Minimizes service disruption by reconverging the spanning tree rapidly after a topology change.",
        "notes": "Target reconvergence is $< 1\\,\\text{s}$ for a single link failure using RSTP proposal/agreement.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0029",
        "title": "MSTP Instance Capacity & Mapping",
        "reference": "IEEE 802.1Q-2022, Clause 14",
        "status": "Active",
        "rationale": "Enables independent per-VLAN forwarding topologies for load balancing.",
        "notes": "Supports up to 64 MST instances with configurable VLAN-to-instance mapping and a single CIST.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0030",
        "title": "BPDU Guard & Root Guard",
        "reference": "IEEE 802.1Q-2022, Clause 13.25",
        "status": "Active",
        "rationale": "Protects the topology from rogue or misconfigured edge devices injecting BPDUs.",
        "notes": "BPDU Guard err-disables edge ports on receipt of a BPDU; Root Guard prevents superior root claims.",
        "owner": "Layer 2 Firmware",
    },

    # Bridging > LAG
    {
        "id": "REQ-0031",
        "title": "LACP Negotiation & Failover",
        "reference": "IEEE 802.1AX-2020, Clause 5",
        "status": "Active",
        "rationale": "Dynamically negotiates member links and removes failed links from the aggregate.",
        "notes": "Supports active and passive LACP modes with a failover time $< 200\\,\\text{ms}$ for member loss.",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0032",
        "title": "Load-Balancing Hash Distribution",
        "reference": "IEEE 802.1AX-2020, Clause 5.2",
        "status": "Active",
        "rationale": "Distributes traffic evenly across member links to maximize aggregate throughput.",
        "notes": "Configurable hashing over L2/L3/L4 fields; distribution skew shall stay within 10% for large flows.",
        "owner": "Layer 2 Firmware",
    },

    # Bridging > FDB
    {
        "id": "REQ-0033",
        "title": "MAC Table Capacity & Aging",
        "reference": "IEEE 802.1Q-2022, Clause 8.7",
        "status": "Active",
        "rationale": "Ensures correct unicast forwarding at scale without flooding established destinations.",
        "notes": "Supports $\\ge 32{,}000$ MAC entries with a configurable aging time of 10-1,000,000 seconds (default 300 s).",
        "owner": "Layer 2 Firmware",
    },
    {
        "id": "REQ-0034",
        "title": "Unknown Unicast Flooding Control",
        "reference": "IEEE 802.1Q-2022, Clause 8.7",
        "status": "Active",
        "rationale": "Limits broadcast/multicast/unknown-unicast flooding to protect link bandwidth.",
        "notes": "Per-port storm control with configurable thresholds; unknown unicast flooding can be disabled per VLAN.",
        "owner": "Layer 2 Firmware",
    },

    # Routing > IPv4
    {
        "id": "REQ-0035",
        "title": "Wire-Speed Longest-Prefix Match",
        "reference": "RFC 1812, Section 4.1",
        "status": "Active",
        "rationale": "Guarantees line-rate forwarding with no packet loss while performing LPM lookups.",
        "notes": "Hardware trie supports IPv4 LPM at full port rate; lookup latency $< 200\\,\\text{ns}$.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0036",
        "title": "Routing Table Capacity",
        "reference": "RFC 1812, Section 3.1",
        "status": "Active",
        "rationale": "Accommodates full internet-scale and enterprise routing tables without control-plane reload.",
        "notes": "IPv4 FIB capacity $\\ge 250{,}000$ prefixes; RIB supports $\\ge 1{,}000{,}000$ paths with ECMP.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0037",
        "title": "Equal-Cost Multipath (ECMP)",
        "reference": "RFC 2992",
        "status": "Active",
        "rationale": "Balances traffic across multiple equal-cost next hops to increase available bandwidth.",
        "notes": "Supports up to 32 ECMP next hops per prefix with per-flow hashing and resilient failover.",
        "owner": "Layer 3 Firmware",
    },

    # Routing > ARP
    {
        "id": "REQ-0038",
        "title": "ARP Cache & Gratuitous ARP",
        "reference": "RFC 826, RFC 5227",
        "status": "Active",
        "rationale": "Maintains accurate IPv4-to-MAC bindings and detects address conflicts on the local segment.",
        "notes": "Configurable ARP cache size and aging; gratuitous ARP is sent on link-up and address change.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0039",
        "title": "Proxy ARP Support",
        "reference": "RFC 1027",
        "status": "Deferred",
        "rationale": "Allows hosts on different subnets to reach each other without changing their default gateway.",
        "notes": "Proxy ARP is disabled by default and can be enabled per interface for legacy deployments.",
        "owner": "Layer 3 Firmware",
    },

    # Routing > ICMP
    {
        "id": "REQ-0040",
        "title": "ICMP Error Message Handling",
        "reference": "RFC 792, RFC 1812 Section 4.3.2",
        "status": "Active",
        "rationale": "Informs sources of unreachable destinations, fragmentation needs and TTL expiry.",
        "notes": "Generates Destination Unreachable, Time Exceeded and Parameter Problem messages per RFC 1812.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0041",
        "title": "ICMP Rate Limiting",
        "reference": "RFC 1812 Section 4.3.2.8",
        "status": "Active",
        "rationale": "Prevents ICMP storms from consuming control-plane CPU and link bandwidth.",
        "notes": "Token-bucket rate limiting is applied per interface and per ICMP error type.",
        "owner": "Layer 3 Firmware",
    },

    # Routing > Fragmentation
    {
        "id": "REQ-0042",
        "title": "MTU & Fragmentation Behaviour",
        "reference": "RFC 1812 Section 4.2",
        "status": "Active",
        "rationale": "Ensures correct forwarding when a datagram exceeds the egress link MTU.",
        "notes": "Default MTU is 1500 bytes (jumbo up to 9216). The DF bit is honoured; otherwise packets are fragmented.",
        "owner": "Layer 3 Firmware",
    },
    {
        "id": "REQ-0043",
        "title": "Path MTU Discovery",
        "reference": "RFC 8201",
        "status": "Active",
        "rationale": "Avoids in-path fragmentation by learning the smallest MTU along a path.",
        "notes": "Supports IPv4 PMTUD (RFC 1191) and emits ICMP Fragmentation Needed with the correct next-hop MTU.",
        "owner": "Layer 3 Firmware",
    },

    # Routing > QoS
    {
        "id": "REQ-0044",
        "title": "Traffic Classification & Marking",
        "reference": "RFC 2474, IEEE 802.1Q-2022 Clause 8.6",
        "status": "Active",
        "rationale": "Assigns traffic classes based on VLAN PCP, DSCP, ACL and port trust settings.",
        "notes": "Supports trust modes (untrusted, 802.1p, DSCP) with per-hop behaviour remapping and policers.",
        "owner": "QoS Firmware",
    },
    {
        "id": "REQ-0045",
        "title": "Egress Scheduling & Shaping",
        "reference": "RFC 2475, IEEE 802.1Q-2022 Clause 8.6.7",
        "status": "Active",
        "rationale": "Controls queue servicing and output rate to meet latency and bandwidth objectives.",
        "notes": "8 queues per port with strict priority plus DWRR; per-queue and per-port shaping supported.",
        "owner": "QoS Firmware",
    },

    # Management > SNMP
    {
        "id": "REQ-0046",
        "title": "MIB-II Object Support",
        "reference": "RFC 1213, RFC 2863",
        "status": "Active",
        "rationale": "Exposes standard interface and system statistics to third-party management systems.",
        "notes": "Implements system, interfaces, ip, icmp, tcp and udp groups of MIB-II plus IF-MIB.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0047",
        "title": "Traps & Informs",
        "reference": "RFC 3414, RFC 3418",
        "status": "Active",
        "rationale": "Delivers asynchronous alerts for link, power, authentication and topology events.",
        "notes": "Configurable trap destinations with SNMPv3 authPriv; informs are retried until acknowledged.",
        "owner": "Management Plane",
    },

    # Management > Syslog
    {
        "id": "REQ-0048",
        "title": "Severity Levels & Transport",
        "reference": "RFC 5424, RFC 5425",
        "status": "Active",
        "rationale": "Ensures events reach collectors reliably and are prioritized by severity.",
        "notes": "Supports syslog severities 0-7 over UDP, TCP and TLS with per-destination filtering.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0049",
        "title": "Local Log Buffer & Rotation",
        "reference": "RFC 5424",
        "status": "Active",
        "rationale": "Preserves recent events locally when remote collectors are unreachable.",
        "notes": "Ring buffer holds $\\ge 50{,}000$ messages; persistent file logging supports size-based rotation.",
        "owner": "Management Plane",
    },

    # Management > NETCONF
    {
        "id": "REQ-0050",
        "title": "NETCONF over SSH",
        "reference": "RFC 6241, RFC 6242",
        "status": "Active",
        "rationale": "Provides secure, transactional configuration sessions for automation clients.",
        "notes": "Supports candidate datastore, confirmed-commit and rollback-on-error with SSH transport.",
        "owner": "Management Plane",
    },
    {
        "id": "REQ-0051",
        "title": "YANG Model Coverage",
        "reference": "RFC 7950, RFC 8342",
        "status": "In Review",
        "rationale": "Provides a complete, standard data model for configuration and state.",
        "notes": "Covers interfaces, VLAN, bridge, routing, ACL and system modules; NMDA datastores are supported.",
        "owner": "Management Plane",
    },

    # Management > Telemetry
    {
        "id": "REQ-0052",
        "title": "gNMI Streaming Telemetry",
        "reference": "gNMI 0.10, RFC 7950",
        "status": "Draft",
        "rationale": "Enables high-frequency, model-driven export of operational state for analytics.",
        "notes": "Supports sampling intervals down to $100\\,\\text{ms}$ and on-change subscriptions over gRPC/TLS.",
        "owner": "Management Plane",
    },

    # Security > ACL
    {
        "id": "REQ-0053",
        "title": "ACL Capacity & Match Fields",
        "reference": "RFC 1812 Section 5.3",
        "status": "Active",
        "rationale": "Provides sufficient programmable match capacity without degrading forwarding performance.",
        "notes": "Supports $\\ge 4{,}000$ rules matching on source/destination IP, protocol, L4 ports, VLAN and DSCP.",
        "owner": "Security Engineering",
    },
    {
        "id": "REQ-0054",
        "title": "Ingress & Egress Filtering",
        "reference": "RFC 2827",
        "status": "Active",
        "rationale": "Blocks spoofed source addresses and unauthorized traffic in both directions.",
        "notes": "Ingress filtering is enabled on all external ports; egress ACLs apply per-port and per-VLAN.",
        "owner": "Security Engineering",
    },

    # Security > Auth
    {
        "id": "REQ-0055",
        "title": "RBAC Roles & Privilege Levels",
        "reference": "ANSI/INCITS 359",
        "status": "Active",
        "rationale": "Enforces least privilege for administrators and automation accounts.",
        "notes": "Four roles: Viewer, Operator, Administrator and Security Officer, each with explicit command scopes.",
        "owner": "Security Engineering",
    },
    {
        "id": "REQ-0056",
        "title": "Secure Cipher Suites & Key Exchange",
        "reference": "RFC 8446, NIST SP 800-52",
        "status": "Active",
        "rationale": "Protects management sessions against eavesdropping and man-in-the-middle attacks.",
        "notes": "TLS 1.3 and SSHv2 only; allows AES-256-GCM, SHA-384 and ECDHE with P-384 or stronger.",
        "owner": "Security Engineering",
    },

    # Hardware > Ports
    {
        "id": "REQ-0057",
        "title": "Auto-MDI/MDIX & Autonegotiation",
        "reference": "IEEE 802.3ab, Clause 40",
        "status": "Active",
        "rationale": "Simplifies cabling and ensures correct link parameters with any peer device.",
        "notes": "Automatically detects straight/crossover wiring and negotiates speed, duplex and flow control.",
        "owner": "Hardware Engineering",
    },
    {
        "id": "REQ-0058",
        "title": "SFP+ Digital Diagnostics (DDM)",
        "reference": "SFF-8472",
        "status": "Active",
        "rationale": "Enables proactive monitoring of optical transceiver health and link budget.",
        "notes": "Exposes temperature, supply voltage, Tx/Rx power and bias current through management interfaces.",
        "owner": "Hardware Engineering",
    },

    # Hardware > Power
    {
        "id": "REQ-0059",
        "title": "Dual PSU Failover",
        "reference": "IEC 62368-1",
        "status": "Active",
        "rationale": "Eliminates a single point of failure in the power delivery path.",
        "notes": "Automatic failover to the surviving PSU in $< 10\\,\\text{ms}$ with no packet loss.",
        "owner": "Hardware Engineering",
    },
    {
        "id": "REQ-0060",
        "title": "Power Consumption Budget",
        "reference": "80 PLUS, Energy Star",
        "status": "Active",
        "rationale": "Keeps operating cost and thermal load within data-center power budgets.",
        "notes": "Typical draw $\\le 150\\,\\text{W}$; maximum draw $\\le 220\\,\\text{W}$ with 80 PLUS Platinum efficiency.",
        "owner": "Hardware Engineering",
    },

    # Hardware > Environment
    {
        "id": "REQ-0061",
        "title": "Operating Temperature Range",
        "reference": "NEBS GR-63-CORE, ETSI EN 300 019",
        "status": "Active",
        "rationale": "Guarantees reliable operation across enterprise wiring closets and carrier sites.",
        "notes": "Continuous operation from $-5^\\circ\\text{C}$ to $+55^\\circ\\text{C}$ ambient; short-term excursion to $+65^\\circ\\text{C}$.",
        "owner": "Hardware Engineering",
    },
    {
        "id": "REQ-0062",
        "title": "Shock & Vibration Resilience",
        "reference": "NEBS GR-63-CORE, Section 4",
        "status": "Active",
        "rationale": "Ensures the device survives shipping and seismic events without functional damage.",
        "notes": "Passes packaged drop, operational vibration and earthquake zone-4 shock profiles.",
        "owner": "Hardware Engineering",
    },
]

DEMO_SAMPLE_PARENT_LINKS = [
    # Level 2 subsystems under the system root
    ("REQ-0002", "REQ-0001"),
    ("REQ-0003", "REQ-0001"),
    ("REQ-0004", "REQ-0001"),
    ("REQ-0005", "REQ-0001"),
    ("REQ-0006", "REQ-0001"),

    # Level 3 bridging features
    ("REQ-0007", "REQ-0002"),
    ("REQ-0008", "REQ-0002"),
    ("REQ-0009", "REQ-0002"),
    ("REQ-0010", "REQ-0002"),

    # Level 3 routing features
    ("REQ-0011", "REQ-0003"),
    ("REQ-0012", "REQ-0003"),
    ("REQ-0013", "REQ-0003"),
    ("REQ-0014", "REQ-0003"),
    ("REQ-0015", "REQ-0003"),

    # Level 3 management features
    ("REQ-0016", "REQ-0004"),
    ("REQ-0017", "REQ-0004"),
    ("REQ-0018", "REQ-0004"),
    ("REQ-0019", "REQ-0004"),

    # Level 3 security features
    ("REQ-0020", "REQ-0005"),
    ("REQ-0021", "REQ-0005"),

    # Level 3 hardware features
    ("REQ-0022", "REQ-0006"),
    ("REQ-0023", "REQ-0006"),
    ("REQ-0024", "REQ-0006"),

    # Level 4 components under VLAN
    ("REQ-0025", "REQ-0007"),
    ("REQ-0026", "REQ-0007"),
    ("REQ-0027", "REQ-0007"),

    # Level 4 components under MSTP
    ("REQ-0028", "REQ-0008"),
    ("REQ-0029", "REQ-0008"),
    ("REQ-0030", "REQ-0008"),

    # Level 4 components under LAG
    ("REQ-0031", "REQ-0009"),
    ("REQ-0032", "REQ-0009"),

    # Level 4 components under FDB
    ("REQ-0033", "REQ-0010"),
    ("REQ-0034", "REQ-0010"),

    # Level 4 components under IPv4
    ("REQ-0035", "REQ-0011"),
    ("REQ-0036", "REQ-0011"),
    ("REQ-0037", "REQ-0011"),

    # Level 4 components under ARP
    ("REQ-0038", "REQ-0012"),
    ("REQ-0039", "REQ-0012"),

    # Level 4 components under ICMP
    ("REQ-0040", "REQ-0013"),
    ("REQ-0041", "REQ-0013"),

    # Level 4 components under fragmentation
    ("REQ-0042", "REQ-0014"),
    ("REQ-0043", "REQ-0014"),

    # Level 4 components under QoS
    ("REQ-0044", "REQ-0015"),
    ("REQ-0045", "REQ-0015"),

    # Level 4 components under SNMP
    ("REQ-0046", "REQ-0016"),
    ("REQ-0047", "REQ-0016"),

    # Level 4 components under syslog
    ("REQ-0048", "REQ-0017"),
    ("REQ-0049", "REQ-0017"),

    # Level 4 components under NETCONF
    ("REQ-0050", "REQ-0018"),
    ("REQ-0051", "REQ-0018"),

    # Level 4 components under telemetry
    ("REQ-0052", "REQ-0019"),

    # Level 4 components under ACL
    ("REQ-0053", "REQ-0020"),
    ("REQ-0054", "REQ-0020"),

    # Level 4 components under authentication
    ("REQ-0055", "REQ-0021"),
    ("REQ-0056", "REQ-0021"),

    # Level 4 components under ports
    ("REQ-0057", "REQ-0022"),
    ("REQ-0058", "REQ-0022"),

    # Level 4 components under power
    ("REQ-0059", "REQ-0023"),
    ("REQ-0060", "REQ-0023"),

    # Level 4 components under environment
    ("REQ-0061", "REQ-0024"),
    ("REQ-0062", "REQ-0024"),
]

DEFAULT_TITLE_METADATA = {
    "title": "Requirements",
    "subtitle": "Requirements repository",
    "version": "1.0",
    "author": "",
    "classification": "Internal",
    "fields": {
        "Document ID": "REQ_DOC_001",
        "Approval": "Draft",
    },
}

DEMO_SAMPLE_TITLE = {
    "title": "Layer 3 Router / Bridge Requirements",
    "subtitle": "IEEE 802.1Q-2022 Bridging and RFC 1812 IPv4 Routing Specification",
    "version": "3.0",
    "date": "2026-12-06",
    "author": "Network Systems Engineering",
    "classification": "Confidential",
    "fields": {
        "Document ID": "L3RB-REQ_SPEC_01",
        "Project Code": "BRIDGE-ROUTER",
        "Approval": "Approved for Engineering",
        "Standards Baseline": "IEEE 802.1Q-2022 / RFC 1812",
    },
}
