from fastapi import APIRouter, Body

from .conversion_environment_discovery import (
    ConversionEnvironmentDiscoveryReq, discover_conversion_environments,
)


def create_conversion_environment_discovery_router(resources_file_provider, nodes_provider, remote_metadata_provider=None,
                                                   project_authorizer=None) -> APIRouter:
    router = APIRouter(tags=["conversion-environment-discovery"])

    @router.post("/api/v66/projects/{project_id}/conversion-environment/discover")
    def discover(project_id: str, payload: ConversionEnvironmentDiscoveryReq = Body(default=ConversionEnvironmentDiscoveryReq())):
        """Read-only candidate query; this endpoint has no save/detect/convert operation."""
        if callable(project_authorizer):
            project_authorizer(project_id)
        resources_file = resources_file_provider() if callable(resources_file_provider) else resources_file_provider
        needs_nodes = payload.mode in (None, "agent") and (
            payload.source in {"agent", "agent_registry"} if payload.source
            else not payload.resource_id)
        node_failure = None
        node_rows = []
        if needs_nodes:
            try:
                node_rows = nodes_provider()
            except Exception as error:
                node_failure = {"source": "agent" if payload.source == "agent" else "agent_registry",
                                "code": "agent_registry_unreadable",
                                "message": f"节点注册读取失败，其他来源候选保留：{type(error).__name__}"}
        result = discover_conversion_environments(project_id, payload, resources_file=resources_file,
                                                  node_rows=node_rows, remote_metadata_provider=remote_metadata_provider)
        if node_failure is not None:
            result["scope"]["agent_registry"] = "unavailable"
        elif not needs_nodes:
            result["scope"]["agent_registry"] = "not_requested"
        if node_failure is not None:
            result["failures"].insert(0, node_failure)
        return result

    return router
