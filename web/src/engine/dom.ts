// DOM handles the imperative engines need. Components register them on mount.
export const dom: {
  vp: HTMLDivElement | null;       // the stage (picture viewport)
  layers: HTMLDivElement | null;   // where picture layers live
  tip: HTMLDivElement | null;      // hover tooltip over a label
} = {vp: null, layers: null, tip: null};
