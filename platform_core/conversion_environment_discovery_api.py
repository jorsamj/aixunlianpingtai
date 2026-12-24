from fastapi import APIRouter, Body

from .conversion_environment_discovery import (
    ConversionEnvironmentDiscoveryReq, discover_conversion_environments,
)


def create_conversion_environment_discovery_router(resources_file_provider, nodes_provider, remote_metadata_provider=None) -> APIRouter:
    router = APIRouter(tags=["conversion-environment-discovery"])

    @router.post("/api/v66/projects/{project_id}/conversion-environment/discover")
    def discover(project_id: str, payload: ConversionEnvironmentDiscoveryReq = Body(default=ConversionEnvironmentDiscoveryReq())):
        """Read-only candidate query; this endpoint has no save/detect/convert operation."""
        resources_file = resources_file_provider() if callable(resources_file_provider) else resources_file_provider
        return discover_conversion_environments(project_id, payload, resources_file=resources_file,
                                                node_rows=nodes_provider(), remote_metadata_provider=remote_metadata_provider)

    return router
