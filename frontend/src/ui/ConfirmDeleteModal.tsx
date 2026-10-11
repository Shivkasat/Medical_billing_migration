import Modal from "./Modal";

// Legacy #deleteModal (templates/client/index.html L566-L579), shared by every delete in the portal.
export default function ConfirmDeleteModal({
  name,
  busy,
  onConfirm,
  onClose,
}: {
  name: string;
  busy: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      title="Confirm Delete"
      titleClassName="text-danger"
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn btn-danger" onClick={onConfirm} disabled={busy}>
            Delete
          </button>
        </>
      }
    >
      <div className="modal-body">
        Delete <strong>{name}</strong>? This cannot be undone.
      </div>
    </Modal>
  );
}
