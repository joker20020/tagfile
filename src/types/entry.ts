export interface ListAttributes {
  size?: number | null
  modifiedAt?: number | null
  createdAt?: number | null
}

export interface Entry extends ListAttributes {
  id: string
  name: string
  path: string
  directory: boolean
  revision: number
  tags: string[]
  fields: Record<string, unknown>
  description?: string
  kind: string
  targetKind?: string | null
  contentState?: string
  workspaceId?: string
  workspaceName?: string
  externalPath?: string
}
