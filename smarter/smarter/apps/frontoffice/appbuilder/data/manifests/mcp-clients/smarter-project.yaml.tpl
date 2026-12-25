---
# Every GitHub repository of The Smarter Project, through the public tools of this
# platform's MCPServer, which indexes the repositories from GitHub every hour: the platform and its
# documentation, https://docs.smarter.sh, the command-line interface, the Python, Node.js and Go
# SDKs, the VS Code extension, the web console and its Smarter Chat component, the quick start, and the cloud
# infrastructure, and their GitHub issues. It also searches and reads the blog, https://blog.smarter.sh: release
# announcements, and articles about how and why Smarter was built.
# Documentation: https://docs.smarter.sh/smarter-platform/system-administration/tools/mcpserver.html#public-tools
#
# Its tools take a repository argument, and the search tools search every repository when it is
# omitted. To read one repository only, use one of the smarter-project-github*.yaml.tpl manifests.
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
  name: smarter_project
  description: Searches and reads the documentation, https://docs.smarter.sh, the source code of every GitHub repository of The Smarter Project, and the blog, https://blog.smarter.sh.
  version: 1.1.0
  tags:
    - app-builder
    - smarter
    - documentation
    - github
    - code
  annotations:
    smarter.sh/mcpclient/documentation: https://docs.smarter.sh/smarter-platform/system-administration/tools/mcpserver.html#public-tools
    smarter.sh/mcpclient/repository: https://github.com/smarter-sh
spec:
  config:
    transport: http
    endpointUrl: ${environment_platform_scheme}://${environment_platform_domain}/api/v1/mcp/smarter-project/
    authType: none
    allowedTools:
      - get_repository_overview
      - search_documentation
      - search_code
      - read_file
      - list_files
      - get_manifest_schema
      - search_blog
      - read_blog_post
      - search_issues
      - read_issue
    includeInstructions: true
    timeout: 30
    cacheTtl: 3600
    isActive: true
    priority: 100
