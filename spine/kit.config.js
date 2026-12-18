// The kit's switches. The landing page, the OBS pages and the tools all read this one file.
//
// look: "hope" is Hope Digital Missions' navy, gold, Hanken Grotesk and Newsreader, drawn flat.
//   It is the default, and what every page falls back to.
//   "stage" keeps Hope's colours and type and turns on the Stage look: obs/pages/stage-overlay.html
//   draws the in-show graphics as brass and enamel objects with three.js. See obs/README.md.
//
// To review without editing this file, add ?look=stage to a page's address. That works only for
// a page opened from this computer.
//
// Keep the line below as it is written: one line, double quotes, nothing after the semicolon.
// The Python tools read it as JSON.
window.KIT_CONFIG = {"look": "hope"};
