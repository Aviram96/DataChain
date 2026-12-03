"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { networkErrorMessage } from "@/lib/api";
import {
  CamerasApiError,
  listArchivedCameras,
  permanentlyDeleteCamera,
  restoreCamera,
  type CameraPublic,
} from "@/lib/cameras-api";
import { restoreFailureMessage } from "@/lib/camera-archive";
import { submitPermanentDelete } from "@/lib/permanent-delete";
import { ui } from "@/lib/ui";

import { ConfirmPanel } from "./confirm-dialog";
import { useToast } from "./toast-provider";

const PAGE_SIZE = 10;

export function ArchivedCameras() {
  const { showToast } = useToast();
  const [cameras, setCameras] = useState<CameraPublic[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(1);
  const [loading, setLoading] = useState(true);

  const loadCameras = useCallback(
    async (pageToLoad: number) => {
      setLoading(true);
      try {
        const data = await listArchivedCameras({
          page: pageToLoad,
          pageSize: PAGE_SIZE,
        });
        setCameras(data.items);
        setTotal(data.total);
        setPage(data.page);
        setPages(data.pages);
      } catch (error) {
        if (error instanceof CamerasApiError) {
          showToast(error.message, "error");
        } else {
          showToast(networkErrorMessage(), "error");
        }
      } finally {
        setLoading(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    void loadCameras(page);
  }, [loadCameras, page]);

  const handleDeleted = useCallback(
    (id: string) => {
      setCameras((current) => {
        const next = current.filter((camera) => camera.id !== id);
        if (next.length === 0 && page > 1) {
          setPage((currentPage) => currentPage - 1);
        }
        return next;
      });
      setTotal((current) => {
        const next = Math.max(0, current - 1);
        setPages(Math.max(1, Math.ceil(next / PAGE_SIZE)));
        return next;
      });
    },
    [page]
  );

  const handleRestore = useCallback(
    async (id: string) => {
      try {
        await restoreCamera(id);
        showToast(
          "Camera restored successfully. Recording will start automatically when the stream is available.",
          "success"
        );
        if (cameras.length === 1 && page > 1) {
          setPage((current) => current - 1);
        } else {
          await loadCameras(page);
        }
      } catch (error) {
        if (error instanceof CamerasApiError) {
          showToast(restoreFailureMessage(error), "error");
        } else {
          showToast(networkErrorMessage(), "error");
        }
        throw error;
      }
    },
    [cameras.length, loadCameras, page, showToast]
  );

  return (
    <div className="space-y-6">
      <div>
        <Link href="/cameras" className={ui.backLink}>
          ← Cameras
        </Link>
        <h1 className={`mt-2 ${ui.pageTitle}`}>Archived cameras</h1>
        <p className={`mt-1 ${ui.pageSubtitle}`}>
          {loading
            ? "Loading…"
            : total === 0
              ? "No archived cameras."
              : `${total} archived camera${total === 1 ? "" : "s"}`}
        </p>
        <p className={`mt-2 ${ui.muted}`}>
          Restoring a camera puts it back on your active list. Recording will
          start automatically when the stream is available.
        </p>
      </div>

      {loading ? (
        <p className={ui.muted}>Loading archived cameras…</p>
      ) : cameras.length === 0 ? (
        <p className={ui.panelMuted}>No archived cameras.</p>
      ) : (
        <div className="grid gap-4 [align-items:start] sm:grid-cols-2">
          {cameras.map((camera) => (
            <ArchivedCameraCard
              key={camera.id}
              camera={camera}
              onRestore={() => handleRestore(camera.id)}
              onDeleted={handleDeleted}
            />
          ))}
        </div>
      )}

      {pages > 1 && total > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-4 border-t border-landing-ink/10 pt-4">
          <p className={ui.hint}>
            Showing {(page - 1) * PAGE_SIZE + 1}–
            {Math.min(page * PAGE_SIZE, total)} of {total} cameras
          </p>
          <div className="flex items-center gap-3">
            <button
              type="button"
              disabled={page <= 1 || loading}
              onClick={() => setPage((current) => current - 1)}
              className={ui.btnSecondary}
            >
              Previous
            </button>
            <span className={ui.muted}>
              Page {page} of {pages}
            </span>
            <button
              type="button"
              disabled={page >= pages || loading}
              onClick={() => setPage((current) => current + 1)}
              className={ui.btnSecondary}
            >
              Next
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ArchivedCameraCard({
  camera,
  onRestore,
  onDeleted,
}: {
  camera: CameraPublic;
  onRestore: () => Promise<void>;
  onDeleted: (id: string) => void;
}) {
  const { showToast } = useToast();
  const [confirming, setConfirming] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const deleteLock = useRef(false);
  const archivedAt = camera.archived_at
    ? new Date(camera.archived_at).toLocaleString()
    : "Unknown date";

  function closeRestore() {
    if (restoring) {
      return;
    }
    setConfirming(false);
  }

  async function handleConfirmRestore() {
    setRestoring(true);
    try {
      await onRestore();
      setConfirming(false);
    } finally {
      setRestoring(false);
    }
  }

  function openRestore() {
    if (restoring || deleting || deleteLock.current) {
      return;
    }
    setDeleteOpen(false);
    setConfirming(true);
  }

  function openDelete() {
    if (restoring || deleting || deleteLock.current) {
      return;
    }
    setConfirming(false);
    setDeleteOpen(true);
  }

  function closeDelete() {
    if (deleting || deleteLock.current) {
      return;
    }
    setDeleteOpen(false);
  }

  async function handleConfirmDelete() {
    setDeleting(true);
    try {
      const outcome = await submitPermanentDelete({
        cameraName: camera.name,
        lock: deleteLock,
        send: (confirmName) => permanentlyDeleteCamera(camera.id, confirmName),
      });
      if (outcome.status === "deleted") {
        showToast(outcome.message, "success");
        setDeleteOpen(false);
        onDeleted(camera.id);
      } else if (outcome.status === "failed") {
        showToast(outcome.message, "error");
      }
    } finally {
      setDeleting(false);
    }
  }

  return (
    <article className={`${ui.panel} flex h-fit flex-col [align-self:start]`}>
      <h2 className="break-words text-lg font-semibold text-landing-ink">
        {camera.name}
      </h2>
      <span className={`mt-2 w-fit ${ui.badgeOffline}`}>Archived</span>

      <dl className="mt-4 space-y-2 text-sm">
        <div>
          <dt className={ui.hint}>Location</dt>
          <dd className="break-words text-landing-ink/80">
            {camera.location?.trim() || "No location"}
          </dd>
        </div>
        <div>
          <dt className={ui.hint}>Archived</dt>
          <dd className="text-landing-ink/80">{archivedAt}</dd>
        </div>
      </dl>

      <div className="mt-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          <Link href={`/cameras/${camera.id}`} className={ui.link}>
            View recordings
          </Link>
          <button
            type="button"
            onClick={openRestore}
            className="text-sm font-medium text-landing-ink/80 transition hover:text-landing-ink"
          >
            Restore
          </button>
          <button
            type="button"
            onClick={openDelete}
            className={`${ui.btnGhostDanger} inline-flex items-center gap-1`}
          >
            <TrashIcon />
            Delete
          </button>
        </div>
      </div>
      {confirming ? (
        <ConfirmPanel
          title="Restore camera?"
          description={
            <>
              {camera.name} keeps its recordings and returns to your active
              cameras. Recording resumes when the stream is available.
            </>
          }
          confirmLabel="Restore"
          busyLabel="Restoring…"
          busy={restoring}
          tone="primary"
          onConfirm={() => void handleConfirmRestore()}
          onCancel={closeRestore}
        />
      ) : null}
      {deleteOpen ? (
        <ConfirmPanel
          title="Delete permanently?"
          description={
            <>{camera.name} will be removed. This cannot be undone.</>
          }
          confirmLabel="Delete"
          busyLabel="Deleting…"
          busy={deleting || deleteLock.current}
          tone="danger"
          onConfirm={() => void handleConfirmDelete()}
          onCancel={closeDelete}
        />
      ) : null}
    </article>
  );
}

function TrashIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      aria-hidden="true"
      className="h-3.5 w-3.5 shrink-0 stroke-current"
      fill="none"
    >
      <path d="M3.2 4.2h9.6" strokeWidth="1.4" strokeLinecap="round" />
      <path
        d="M6.2 4.1V3.1h3.6v1"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M4.4 4.4l.6 8.1h5.9l.6-8.1"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path
        d="M6.6 6.4v4.2M9.4 6.4v4.2"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </svg>
  );
}
