import { vi } from 'vitest'

// The sandbox doesn't install Node's types.
declare const process: { env: Record<string, string | undefined> }

/** Captures the worker's starting state once; the returned reset restores it after each file. */
export function installSharedStateReset(): () => void {
  const pendingTimers = trackTimers()
  const pendingAnimationFrames = trackAnimationFrames()
  const listeners = trackWindowAndDocumentListeners()
  const globalsAtStart = new Map(
    Object.getOwnPropertyNames(globalThis).map((name) => [name, Object.getOwnPropertyDescriptor(globalThis, name)]),
  )
  // Accessor globals (window.name in the real worker is one) hold their value behind a setter, so
  // the value is snapshotted through the getter; the descriptor alone cannot see a change.
  const accessorValuesAtStart = new Map<string, unknown>()
  for (const [name, descriptor] of globalsAtStart) {
    if (descriptor === undefined || 'value' in descriptor || !descriptor.configurable) {
      continue
    }
    try {
      accessorValuesAtStart.set(name, (globalThis as Record<string, unknown>)[name])
    } catch {
      // a getter that throws can be neither snapshotted nor restored
    }
  }
  const envAtStart = { ...process.env }
  const headAtStart = document.head.innerHTML
  const htmlAttributesAtStart = attributesOf(document.documentElement)
  const bodyAttributesAtStart = attributesOf(document.body)
  const titleAtStart = document.title
  const urlAtStart = location.href
  const historyStateAtStart: unknown = history.state

  return () => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    vi.restoreAllMocks()

    // Frames go first: jsdom runs them off one interval and stops firing any if it's cleared under them.
    pendingAnimationFrames.forEach((cancel) => cancel())
    pendingAnimationFrames.clear()
    pendingTimers.forEach((clear) => clear())
    pendingTimers.clear()
    listeners.forEach((clear) => clear())
    listeners.clear()

    for (const name of Object.getOwnPropertyNames(globalThis)) {
      if (name.startsWith('__vitest') || name === '__retoolResetSharedState') {
        continue
      }
      const before = globalsAtStart.get(name)
      if (before === undefined) {
        Reflect.deleteProperty(globalThis, name)
      } else if ('value' in before && before.configurable) {
        const current = Object.getOwnPropertyDescriptor(globalThis, name)
        if (current !== undefined && 'value' in current && current.value !== before.value) {
          Object.defineProperty(globalThis, name, before)
        }
      } else if (before.configurable && accessorValuesAtStart.has(name)) {
        const valueAtStart = accessorValuesAtStart.get(name)
        if ((globalThis as Record<string, unknown>)[name] !== valueAtStart) {
          ;(globalThis as Record<string, unknown>)[name] = valueAtStart
        }
      }
    }
    for (const [name, descriptor] of globalsAtStart) {
      if (descriptor !== undefined && !Object.hasOwn(globalThis, name)) {
        Object.defineProperty(globalThis, name, descriptor)
      }
    }

    for (const name of Object.keys(process.env)) {
      if (!(name in envAtStart)) {
        delete process.env[name]
      }
    }
    Object.assign(process.env, envAtStart)

    localStorage.clear()
    sessionStorage.clear()
    // document.cookie lists only the current path's cookies. Vitest's jsdom global is typed only
    // through @types/jsdom, which the sandbox doesn't install.
    ;(Reflect.get(globalThis, 'jsdom') as JsdomWithCookieJar).cookieJar.removeAllCookiesSync()

    document.body.replaceChildren()
    // The title restore must precede the head restore: jsdom's title setter appends an empty
    // <title> element when the title is '', which would re-dirty the head it just restored.
    document.title = titleAtStart
    document.head.innerHTML = headAtStart
    restoreAttributes(document.documentElement, htmlAttributesAtStart)
    restoreAttributes(document.body, bodyAttributesAtStart)
    history.replaceState(historyStateAtStart, '', urlAtStart)

    vi.resetModules()
  }
}

// Timers get Node's types where they're installed and DOM's otherwise, so ids stay unknown and
// Object.assign keeps Node's required properties (like setTimeout.__promisify__).
function trackTimers(): Map<unknown, () => void> {
  const pending = new Map<unknown, () => void>()
  const { setTimeout: realSetTimeout, clearTimeout: realClearTimeout, setInterval: realSetInterval, clearInterval: realClearInterval } =
    globalThis

  globalThis.setTimeout = Object.assign(
    (handler: (...args: unknown[]) => void, timeout?: number, ...args: unknown[]) => {
      const id = realSetTimeout(
        (...callArgs: unknown[]) => {
          pending.delete(id)
          handler(...callArgs)
        },
        timeout,
        ...args,
      )
      pending.set(id, () => realClearTimeout(id))
      return id
    },
    realSetTimeout,
  )
  globalThis.setInterval = Object.assign(
    (handler: (...args: unknown[]) => void, timeout?: number, ...args: unknown[]) => {
      const id = realSetInterval(handler, timeout, ...args)
      pending.set(id, () => realClearInterval(id))
      return id
    },
    realSetInterval,
  )
  globalThis.clearTimeout = (id?: Parameters<typeof realClearTimeout>[0]) => {
    if (id !== undefined) {
      pending.delete(id)
    }
    realClearTimeout(id)
  }
  globalThis.clearInterval = (id?: Parameters<typeof realClearInterval>[0]) => {
    if (id !== undefined) {
      pending.delete(id)
    }
    realClearInterval(id)
  }
  return pending
}

function trackAnimationFrames(): Map<number, () => void> {
  const pending = new Map<number, () => void>()
  const { requestAnimationFrame: realRequestAnimationFrame, cancelAnimationFrame: realCancelAnimationFrame } = globalThis

  globalThis.requestAnimationFrame = (callback: FrameRequestCallback) => {
    const handle = realRequestAnimationFrame((time) => {
      pending.delete(handle)
      callback(time)
    })
    pending.set(handle, () => realCancelAnimationFrame(handle))
    return handle
  }
  globalThis.cancelAnimationFrame = (handle: number) => {
    pending.delete(handle)
    realCancelAnimationFrame(handle)
  }
  return pending
}

type JsdomWithCookieJar = { cookieJar: { removeAllCookiesSync: () => void } }

type TrackedListener = { target: Window | Document; type: string; listener: EventListenerOrEventListenerObject; capture: boolean }

function trackWindowAndDocumentListeners(): Map<TrackedListener, () => void> {
  const added = new Map<TrackedListener, () => void>()
  const captureOf = (options?: boolean | EventListenerOptions) =>
    typeof options === 'boolean' ? options : options?.capture === true
  const findKey = (
    target: Window | Document,
    type: string,
    listener: EventListenerOrEventListenerObject,
    capture: boolean,
  ) =>
    Array.from(added.keys()).find(
      (key) => key.target === target && key.type === type && key.listener === listener && key.capture === capture,
    )

  for (const target of [window, document]) {
    const realAdd = target.addEventListener.bind(target)
    const realRemove = target.removeEventListener.bind(target)
    target.addEventListener = (
      type: string,
      listener: EventListenerOrEventListenerObject | null,
      options?: boolean | AddEventListenerOptions,
    ) => {
      // A null listener registers nothing in the DOM, so it can return early.
      if (listener === null) {
        return
      }
      realAdd(type, listener, options)
      // A const so the deferred remove keeps the non-null type TS narrowed here.
      const tracked = listener
      const capture = captureOf(options)
      if (findKey(target, type, tracked, capture) === undefined) {
        added.set({ target, type, listener: tracked, capture }, () => realRemove(type, tracked, options))
      }
    }
    target.removeEventListener = (
      type: string,
      listener: EventListenerOrEventListenerObject | null,
      options?: boolean | EventListenerOptions,
    ) => {
      if (listener === null) {
        return
      }
      realRemove(type, listener, options)
      const key = findKey(target, type, listener, captureOf(options))
      if (key !== undefined) {
        added.delete(key)
      }
    }
  }
  return added
}

function attributesOf(element: Element): Map<string, string> {
  return new Map(Array.from(element.attributes, (attribute): [string, string] => [attribute.name, attribute.value]))
}

function restoreAttributes(element: Element, attributesAtStart: Map<string, string>): void {
  for (const attribute of Array.from(element.attributes)) {
    if (attributesAtStart.get(attribute.name) !== attribute.value) {
      element.removeAttribute(attribute.name)
    }
  }
  for (const [name, value] of attributesAtStart) {
    if (element.getAttribute(name) !== value) {
      element.setAttribute(name, value)
    }
  }
}
