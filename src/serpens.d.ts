declare module 'https://sdk.serpens.invalid/bridge.js' {
  export class Bridge {
    invoke<T>(command: string, args: Record<string, unknown>, options?: {
      signal?: AbortSignal
      timeoutMs?: number
    }): Promise<T>
    listen(
      topic: string,
      filter: Record<string, unknown>,
      callback: (payload: unknown) => void,
    ): Promise<() => Promise<void>>
  }
}
