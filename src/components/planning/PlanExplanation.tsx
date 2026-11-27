"use client";

import type { PlanningJob } from "../../lib/planning";

/**
 * Shows how a plan was assembled, and — when it could not be finished — the
 * measured reasons and the concrete things the traveller can change.
 *
 * All numbers come from the backend explanation, which is derived from the same
 * route legs and opening windows the solver used. Nothing is recomputed here, so
 * this panel can never disagree with the timeline it sits above.
 */
export function PlanExplanation({ job }: { job: PlanningJob }) {
  const info = job.result?.explanation;
  if (!info) return null;

  const { driving, day_budget: budget, visits } = info;
  const failed = info.reasons.length > 0;

  return (
    <section
      className={
        "rounded-2xl border p-5 " +
        (failed ? "border-[#c87543] bg-[#fdf6ee]" : "border-[#e8d9c2] bg-[#fffdf9]")
      }
      data-plan-explanation
    >
      <h2 className="font-serif text-xl">
        {failed ? "Why this plan could not be finished" : "How this plan was built"}
      </h2>

      <dl className="mt-4 grid gap-x-5 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div className="min-w-0">
          <dt className="text-xs text-[#796b5d]">Starting point</dt>
          <dd className="mt-1 truncate font-semibold">
            {driving.origin || job.request.origin}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-[#796b5d]">Temple</dt>
          <dd className="mt-1 truncate font-semibold">{driving.temple || "—"}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-[#796b5d]">Round trip</dt>
          <dd className="mt-1 font-semibold">
            {driving.round_trip_km ? `${driving.round_trip_km} km` : "not measured"}
            {driving.out_minutes ? (
              <span className="ml-1 font-normal text-[#796b5d]">
                ({Math.round(((driving.out_minutes || 0) + (driving.back_minutes || 0)) / 6) / 10} h
                driving)
              </span>
            ) : null}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-[#796b5d]">Your day</dt>
          <dd className="mt-1 font-semibold">
            {budget.departure}–{budget.finish}
            <span className="ml-1 font-normal text-[#796b5d]">({budget.usable})</span>
          </dd>
        </div>
      </dl>

      {failed && (
        <>
          <ul className="mt-4 space-y-2 text-sm leading-6">
            {info.reasons.map((reason, index) => (
              <li key={index} className="flex gap-2">
                <span aria-hidden="true" className="text-[#c2511f]">
                  ▸
                </span>
                <span className="min-w-0">{reason}</span>
              </li>
            ))}
          </ul>

          {info.fixes.length > 0 && (
            <div className="mt-5 rounded-xl bg-white/70 p-4">
              <h3 className="text-sm font-semibold">What you can change</h3>
              <ul className="mt-2 space-y-2 text-sm leading-6">
                {info.fixes.map((fix) => (
                  <li key={fix.action} className="flex gap-2">
                    <span aria-hidden="true" className="text-[#82501c]">
                      ✓
                    </span>
                    <span className="min-w-0">{fix.label}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {!failed && (
        <p className="mt-3 text-sm text-[#796b5d]">
          {visits.planned} visit{visits.planned === 1 ? "" : "s"} placed across{" "}
          {job.result?.days.length ?? 0} day
          {(job.result?.days.length ?? 0) === 1 ? "" : "s"}.
        </p>
      )}

      <details className="mt-4" open={failed}>
        <summary className="cursor-pointer text-sm font-semibold">
          Step by step: how this itinerary was planned
        </summary>
        <ol className="mt-3 space-y-2 text-sm leading-6">
          {info.timeline.map((step) => (
            <li key={step.step} className="flex gap-3">
              <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#f4e7d0] text-[11px] font-semibold text-[#82501c]">
                {step.step}
              </span>
              <span className="min-w-0">
                <strong className="font-semibold">{step.what}</strong>
                {step.detail && (
                  <span className="block break-words text-[#796b5d]">{step.detail}</span>
                )}
              </span>
            </li>
          ))}
        </ol>
      </details>
    </section>
  );
}
