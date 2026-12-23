# WSL Commander - Container Support Design

## Overview
This document outlines the design for adding WSL container support to WSL Commander.

## Architecture Decision: Unified Page with Filters

### Design Choice
- **Single "Distributions" page** showing both WSL distros AND containers
- **Filter mechanism** to toggle visibility: All | Distros Only | Containers Only
- **Expandable cards** for containers to show detailed information without cluttering

### UI Layout

```
┌─────────────────────────────────────────────────────────────┐
│  Installed Distributions                          🔄         │
├─────────────────────────────────────────────────────────────┤
│  Filter: [All ▼] [Distros Only] [Containers Only]           │
├─────────────────────────────────────────────────────────────┤
│  ┌──────────────────────────────────────────────────────┐   │
│  │ [🐧] Ubuntu-22.04          ● Running  WSL2          │   │  <- Distro Card
│  │      [Set Default] [Export]  [Stop] [Remove]        │   │
│  └──────────────────────────────────────────────────────┘   │
│                                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ [🐳] nginx-web            ● Running                  │   │  <- Container Card (collapsed)
│  │      Ports: 80:8080/tcp   Image: nginx:latest        │   │
│  │      [▼ Details] [Stop] [Remove] [Logs]             │   │
│  └──────────────────────────────────────────────────────┘   │
│                                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ [🐳] postgres-db          ● Running                  │   │  <- Container Card (expanded)
│  │      Ports: 5432:5432/tcp   Image: postgres:14       │   │
│  │      [▲ Details] [Stop] [Remove] [Logs]             │   │
│  │  ┌────────────────────────────────────────────────┐  │   │
│  │  │ ID: abc123def456                               │  │   │
│  │  │ Volumes:                                       │  │   │
│  │  │   • /data/postgres:/var/lib/postgresql/data    │  │   │
│  │  │ Environment:                                   │  │   │
│  │  │   • POSTGRES_PASSWORD=***                      │  │   │
│  │  │   • POSTGRES_DB=myapp                          │  │   │
│  │  │ Resources:                                     │  │   │
│  │  │   • CPU: 2.5%  Memory: 128MB / 512MB          │  │   │
│  │  │ Network: bridge  Restart: unless-stopped       │  │   │
│  │  └────────────────────────────────────────────────┘  │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

## Component Structure

### Models
- `Distro` (existing) - WSL distribution model
- `Container` (new) - WSL container model with ports, volumes, etc.
- `EntityType` (new) - Enum to distinguish entity types
- `PortMapping`, `VolumeMapping` - Container-specific data structures

### Cards
- `DistroCard` (existing) - Card for WSL distributions
- `ContainerCard` (new) - Expandable card for containers
  - Collapsed: Name, image, status, port summary, basic actions
  - Expanded: Full details including volumes, env vars, resources

### Workers
- `wsl_worker.py` (existing) - WSL distribution operations
- `container_worker.py` (new) - Container operations:
  - `ListContainersWorker` - List all containers
  - `CreateContainerWorker` - Create a new container
  - `StartContainerWorker` - Start a container
  - `StopContainerWorker` - Stop a container
  - `RemoveContainerWorker` - Remove a container
  - `GetContainerLogsWorker` - Fetch container logs
  - `InspectContainerWorker` - Get detailed container info

### Pages
- `distros_page.py` - Modified to show both distros and containers
  - Add filter buttons/dropdown
  - Handle mixed card types
  - Unified refresh mechanism
- `container_create_page.py` (new) - Create containers
  - Local images, optional Docker Hub discovery, manual image reference

## Filter Implementation

### Filter States
```python
class EntityFilter(Enum):
    ALL = "all"
    DISTROS_ONLY = "distros"
    CONTAINERS_ONLY = "containers"
```

### Filter Logic
- Cards are shown/hidden based on filter state
- Filter persists during session (saved in page state)
- Default: Show all

## Card Expansion Behavior

### Interaction
- Click "▼ Details" button to expand
- Click "▲ Details" button to collapse
- Only one container card expanded at a time (auto-collapse others)
- Smooth animation for expand/collapse

### Expanded Content
- Container ID (short)
- All port mappings
- All volume mounts
- Environment variables (passwords masked)
- Resource usage (CPU, Memory)
- Network mode
- Restart policy
- Created timestamp

## Visual Differentiation

### Logo Strategy
- Distros: Use distribution-specific logos (ubuntu.png, debian.png, etc.)
- Containers: 
  - Primary: docker.png
  - Future: Detect base image and use corresponding logo
    - nginx-based → custom nginx icon or docker.png
    - ubuntu-based → ubuntu.png with small docker badge
  
### Badge Indicators
- Distros: "★ Default" badge for default distro
- Containers: Different colored status indicator
  - Running: Green (●)
  - Stopped: Gray (●)
  - Paused: Yellow (●)

### Card Styling
- Distros: Current styling (subtle gradient or solid)
- Containers: Slightly different border or accent color to distinguish at a glance

## Technical Considerations

### Performance
- Listing containers may be slower than listing distros
- Use separate workers for each entity type
- Run in parallel, merge results
- Cache expanded state to avoid re-fetching

### Error Handling
- If container API not available (old WSL version), hide container filter option
- Show info message: "Container support requires WSL version X.X or higher"
- Gracefully degrade to distros-only mode

### State Management
- Track which containers are expanded
- Store filter preference
- Handle refresh while maintaining expanded state

## Future Enhancements (Post-MVP)

1. **Search/Filter by name** - Text filter in addition to type filter
2. **Sorting** - Sort by name, status, resource usage
3. **Bulk operations** - Select multiple items, stop/start all
4. **Resource graphs** - Small CPU/memory sparklines on cards
5. **Quick actions menu** - Right-click context menu
6. **Container stats dashboard** - Overview of total resource usage
7. **Network visualization** - Show containers on same network

## Implementation Phases

### Phase 1: Foundation (When WSL containers release)
- Create Container model
- Create ContainerWorker with basic operations
- Update DistrosPage to support mixed entities
- Implement filter UI
- Basic ContainerCard (no expansion yet)

### Phase 2: Enhanced Cards
- Implement expandable ContainerCard
- Add detailed information display
- Add container logs viewing
- Improve visual differentiation

### Phase 3: Container Creation
- Separate Create Container page with shortcut from the Distributions page
- Choose a local image, search public Docker Hub repositories/tags, or type an image reference
- Docker Hub failures never disable local images or manual entry
- Validate name, ports, volumes and environment; create stopped or run detached
- Refresh the container list on success

## Notes

- ~~Wait for official Microsoft WSL container release before implementing~~ **Done.** The backend
  is Microsoft's **`wslc.exe`** CLI for Linux containers on WSL 2 (not Windows containers),
  available with WSL 2.9.3+. Use `wsl --update` to get the latest WSL release; see
  [Microsoft's WSL container guide](https://learn.microsoft.com/en-us/windows/wsl/tutorials/wsl-containers).
  It can live in the WSL install directory (`C:\Program Files\WSL\wslc.exe`) rather than on
  the system PATH — the app resolves its absolute path via `app/utils/wslc_locator.py` and
  adds the WSL dir to its *own* process PATH only.
- `wslc` supports `--format json` on `list`, `image list`, and `stats`, which the workers use for
  reliable parsing.
- Command surface used: `list --all --format json`, `inspect`, `start`, `stop`, `remove [-f]`,
  `logs -n`, `stats --format json`.

### Implementation status

- **Phase 1 (Foundation): Done** — `Container` model, `container_worker.py`, unified page with
  filter, basic container cards, start/stop/remove wiring, graceful degradation.
- **Phase 2 (Enhanced cards): Done** — expandable cards with lazy `inspect` details (ports, volumes,
  masked env, network, restart policy, created), logs viewer, best-effort resource stats,
  expand-state preservation across refresh.
- **Phase 3 (Container creation): Done** — separate page, local image picker,
  optional Docker Hub search and tags, manual image entry, creation worker, and list refresh.

- Monitor Microsoft documentation for changes to the exact `wslc` CLI commands and JSON schema.


