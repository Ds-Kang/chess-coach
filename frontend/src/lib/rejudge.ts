import type { JudgeEngine } from '../types'

/**
 * Whether the server's `judge_engine` asks for the re-judge offer: another engine judged shown moves, a pass can
 * start, the user has not kept them, and the running engine is the one chosen (not the bundled fallback).
 */
export function rejudgeOffered(engine: JudgeEngine | undefined): engine is JudgeEngine {
  return engine !== undefined && engine.differs && engine.can_rejudge && !engine.declined && !engine.running?.fallback
}
