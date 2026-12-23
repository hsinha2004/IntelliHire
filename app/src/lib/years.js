const years = (n) => `${n} year${n === 1 ? "" : "s"}`;

/** What the job asks for against what a resume shows; has is null when the resume gives no dates to count. */
export const yearsText = ({ asked, has }, whose) =>
  `Asks for ${years(asked)} of experience; ${whose} ${has == null ? "doesn't say how many" : has < 1 ? "shows less than one" : `shows about ${Math.round(has)}`}.`;
