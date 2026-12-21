// The server sends UTC times without the "Z", and JavaScript reads such a time as local time: put the Z back.
export const asUtc = (d) => new Date(d.endsWith?.("Z") ? d : `${d}Z`);
