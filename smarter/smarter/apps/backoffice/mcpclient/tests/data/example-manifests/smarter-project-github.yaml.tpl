# A copy of https://github.com/smarter-sh/example-manifests/blob/main/smarter/mcp-clients/smarter-project-github.yaml.tpl, for unit tests.
---
# The Smarter Project's GitHub repository smarter-sh/smarter, through the public tools of this
# platform's MCPServer, which indexes the repository from GitHub every hour.
# Repository: https://github.com/smarter-sh/smarter
# Documentation: https://docs.smarter.sh/smarter-platform/system-administration/tools/mcpserver.html#public-tools
#
# The MCPServer serves its public tools at one endpoint per repository, so this client reads only
# smarter-sh/smarter.
# The smarter_sdk_guide LLMClient uses several such clients, one per repository:
# see the other smarter-project-github*.yaml.tpl manifests, and smarter-project.yaml.tpl, which
# reads all of them.
#
# This file is a string.Template: load_from_github fills in the scheme and domain of the
# platform that applies it, from smarter_settings.environment_url and
# smarter_settings.environment_platform_domain, e.g. https://alpha.platform.example.com, or
# http://localhost:9357 in local development, so that this MCPClient connects to the MCPServer of
# its own platform.
#
# The MCPServer's public endpoint requires no authentication. The tools that this MCPClient
# allows are read-only.
apiVersion: smarter.sh/v1
kind: MCPClient
metadata:
  name: smarter_project_github
  description: Searches and reads the documentation, https://docs.smarter.sh, and the source code of the Smarter platform, in The Smarter Project's GitHub repository smarter-sh/smarter.
  version: 2.0.0
  tags:
    - smarter
    - documentation
    - github
    - code
  annotations:
    - smarter.sh/mcpclient/documentation: https://docs.smarter.sh/smarter-platform/system-administration/tools/mcpserver.html#public-tools
    - smarter.sh/mcpclient/repository: https://github.com/smarter-sh/smarter
spec:
  config:
    transport: http
    endpointUrl: ${environment_platform_scheme}://${environment_platform_domain}/api/v1/mcp/smarter-project/smarter/
    authType: none
    allowedTools:
      - get_repository_overview
      - search_documentation
      - search_code
      - read_file
      - list_files
    includeInstructions: true
    timeout: 30
    cacheTtl: 3600
    isActive: true
    priority: 100
