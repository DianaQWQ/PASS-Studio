import { useLayoutEffect, useRef, useState } from "react";

/** Fit the complete image without upscaling it; zoom creates a scrollable canvas. */
export default function PlotPreview({
  src,
  alt,
  zoom,
}: {
  src: string;
  alt: string;
  zoom: number;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [bounds, setBounds] = useState({ width: 0, height: 0 });
  const [image, setImage] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const element = viewport.current;
    if (!element) return;
    const update = () =>
      setBounds({ width: element.clientWidth, height: element.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const fit =
    image.width && image.height
      ? Math.min(
          1,
          Math.max(1, bounds.width - 40) / image.width,
          Math.max(1, bounds.height - 40) / image.height,
        )
      : 1;
  return (
    <div className="figure-stage image-viewport" ref={viewport}>
      <div className="figure-content">
        <img
          src={src}
          alt={alt}
          onLoad={(event) =>
            setImage({
              width: event.currentTarget.naturalWidth,
              height: event.currentTarget.naturalHeight,
            })
          }
          style={
            image.width
              ? {
                  width: Math.max(1, Math.round(image.width * fit * zoom)),
                  height: Math.max(1, Math.round(image.height * fit * zoom)),
                }
              : { maxWidth: "100%", maxHeight: "100%" }
          }
        />
      </div>
    </div>
  );
}
