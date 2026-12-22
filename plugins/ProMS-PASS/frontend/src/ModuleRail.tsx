import { Fragment, useEffect, useState } from "react";
export default function ModuleRail({
  items,
  value,
  onChange,
  className = "custom-modules",
  label = "模块",
}: {
  items: { key: string; label: string; group?: string }[];
  value: string;
  onChange: (key: string) => void;
  className?: string;
  label?: string;
}) {
  const [folded, setFolded] = useState(() => window.innerWidth < 1100);
  useEffect(() => {
    const resize = () => {
      if (window.innerWidth < 1100) setFolded(true);
    };
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, []);
  return (
    <nav
      className={className + " module-rail" + (folded ? " folded" : "")}
      aria-label={label}
    >
      <button
        className="module-fold"
        aria-label={(folded ? "展开" : "收起") + label}
        aria-expanded={!folded}
        onClick={() => setFolded(!folded)}
      >
        {folded ? "›" : "‹"}
      </button>
      {folded ? (
        <select
          title={label}
          aria-label={"选择" + label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        >
          {items.map((x) => (
            <option value={x.key} key={x.key}>
              {x.label}
            </option>
          ))}
        </select>
      ) : (
        items.map((x, i) => (
          <Fragment key={x.key}>
            {x.group && x.group !== items[i - 1]?.group && <h3>{x.group}</h3>}
            <button
              key={x.key}
              className={value === x.key ? "selected" : ""}
              onClick={() => onChange(x.key)}
            >
              {x.label}
            </button>
          </Fragment>
        ))
      )}
    </nav>
  );
}
