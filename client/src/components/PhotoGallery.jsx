import PhotoCard from "./PhotoCard";

export default function PhotoGallery({
  matches,
  selectedIds,
  sessionCleared,
  onToggleSelect,
  onOpenLightbox,
  onDownloadSingle,
}) {
  if (!matches.length) return null;

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
      {matches.map((photo) => (
        <PhotoCard
          key={photo.photo_id}
          photo={photo}
          selected={selectedIds.has(photo.photo_id)}
          sessionCleared={sessionCleared}
          onToggleSelect={onToggleSelect}
          onOpenLightbox={onOpenLightbox}
          onDownloadSingle={onDownloadSingle}
        />
      ))}
    </div>
  );
}
