export interface Entry {
  id: string
  name: string
  path: string
  directory: boolean
  revision: number
  tags: string[]
  fields: Record<string, unknown>
  kind: string
  targetKind?: string | null
  contentState?: string
  workspaceId?: string
  workspaceName?: string
  externalPath?: string
}
