import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type TrainSession } from '../api/client.ts'
import { useT } from '../i18n/index.ts'

// Train Studio: chat-driven, full-auto weight training. State a goal in plain
// language; the brain plans and runs weight changes (fine-tune / merge / edit /
// prune-quantize), evaluates each round, and keeps the best model pinned.
export default function TrainChat() {
  const { t } = useT()
  const [session, setSession] = useState<TrainSession | null>(null)
  const [history, setHistory] = useState<TrainSession[]>([])
  const [goal, setGoal] = useState('')
  const [baseModel, setBaseModel] = useState('llama@1')
  const [target, setTarget] = useState('0.9')
  const [steer, setSteer] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await api.listTrainSessions())
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load sessions.')
    }
  }, [])

  useEffect(() => {
    void refreshHistory()
  }, [refreshHistory])

  async function handleStart(e: FormEvent) {
    e.preventDefault()
    if (!goal.trim() || !baseModel.trim()) return
    setBusy(true)
    setError(null)
    try {
      const s = await api.startTrainSession({
        goal: goal.trim(),
        base_model: baseModel.trim(),
        target_value: Number(target) || 0.9,
      })
      setSession(s)
      setGoal('')
      await refreshHistory()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to start session.')
    } finally {
      setBusy(false)
    }
  }

  async function handleSteer(e: FormEvent) {
    e.preventDefault()
    if (!session || !steer.trim()) return
    setBusy(true)
    setError(null)
    try {
      const s = await api.sendTrainMessage(session.id, steer.trim())
      setSession(s)
      setSteer('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Message failed.')
    } finally {
      setBusy(false)
    }
  }

  async function load(id: string) {
    setError(null)
    try {
      setSession(await api.getTrainSession(id))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to load session.')
    }
  }

  return (
    <section className="admin">
      <div className="panel">
        <h2>{t('trainstudio.title')}</h2>
        <p className="muted">{t('trainstudio.intro')}</p>
        <form className="create-form" onSubmit={handleStart}>
          <div className="field">
            <label htmlFor="ts-goal">{t('trainstudio.goal')}</label>
            <textarea
              id="ts-goal"
              className="cell-editor"
              rows={2}
              value={goal}
              placeholder={t('trainstudio.goalPlaceholder')}
              onChange={(e) => setGoal(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="ts-base">{t('trainstudio.baseModel')}</label>
            <input
              id="ts-base"
              value={baseModel}
              onChange={(e) => setBaseModel(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="ts-target">{t('trainstudio.target')}</label>
            <input
              id="ts-target"
              type="number"
              step="0.01"
              min="0"
              max="1"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            />
          </div>
          <button
            type="submit"
            className="btn-primary"
            disabled={busy || !goal.trim() || !baseModel.trim()}
          >
            {t('trainstudio.start')}
          </button>
        </form>
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : null}
      </div>

      {history.length > 0 ? (
        <div className="panel">
          <h3>{t('trainstudio.sessions')}</h3>
          <ul className="muted">
            {history.map((s) => (
              <li key={s.id}>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => void load(s.id)}
                >
                  {s.goal.slice(0, 48) || s.id} — {s.status} (
                  {s.best_score ?? 'n/a'})
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {session ? (
        <>
          <div className="panel">
            <h3>{t('trainstudio.conversation')}</h3>
            <p className="muted">
              {t('trainstudio.status')}: <strong>{session.status}</strong> ·{' '}
              {t('trainstudio.best')}: <strong>{session.best_ref || '—'}</strong> (
              {session.best_score ?? 'n/a'}) · brain: {session.brain_kind}
            </p>
            <div className="chat-log" role="log" aria-live="polite">
              {session.messages.map((m, i) => (
                <p key={i} className={m.role === 'user' ? 'chat-user' : 'chat-agent'}>
                  <strong>{m.role}:</strong> {m.text}
                </p>
              ))}
            </div>
            <form className="create-form" onSubmit={handleSteer}>
              <div className="field">
                <label htmlFor="ts-steer">{t('trainstudio.steer')}</label>
                <input
                  id="ts-steer"
                  value={steer}
                  onChange={(e) => setSteer(e.target.value)}
                  disabled={session.status !== 'running'}
                />
              </div>
              <button
                type="submit"
                className="btn-secondary"
                disabled={busy || session.status !== 'running' || !steer.trim()}
              >
                {t('trainstudio.send')}
              </button>
            </form>
          </div>

          <div className="panel">
            <h3>{t('trainstudio.rounds')}</h3>
            {session.rounds.length === 0 ? (
              <p className="muted">—</p>
            ) : (
              <table>
                <caption className="sr-only">{t('trainstudio.rounds')}</caption>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">Plan</th>
                    <th scope="col">Score</th>
                    <th scope="col">Best</th>
                    <th scope="col">Decision</th>
                  </tr>
                </thead>
                <tbody>
                  {session.rounds.map((r) => (
                    <tr key={r.index}>
                      <td>{r.index}</td>
                      <td>{r.plan.summary}</td>
                      <td>{r.score ?? 'n/a'}</td>
                      <td>{r.best_ref || '—'}</td>
                      <td>
                        <span className="badge">{r.action.kind}</span> {r.action.reason}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      ) : null}
    </section>
  )
}
