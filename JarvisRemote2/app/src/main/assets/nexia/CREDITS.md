# Credits

MIRA-HUD builds on two **MIT-licensed** community components from
[21st.dev](https://21st.dev/community/components):

- **Animated shader background** - `components/ShaderBackground.jsx` (the WebGL wave backdrop, tinted violet here).
- **Overview lamp panel** - the glowing filament HUD in `components/MiraOverviewPanel.tsx`.

Both are used under the MIT license, which permits reuse (including commercial) provided
attribution is kept - hence this file. If you fork MIRA-HUD, please keep this attribution.

"On this day" text comes from Wikipedia's public feed (CC BY-SA). Weather comes from
[open-meteo](https://open-meteo.com) (free, no key).

Everything else (the field, the ring, the light lines, the particle core, the status bar and
the app wiring) is original to this project.

NEXIA uses an adapted WebGL wrapper of the original MiraField.jsx fragment shader from the supplied MIRA-HUD-main.zip. The original file and MIT license are included. NEXIA artwork was generated for this project; the mask, patch rendering, face deformation, orbital effects and startup choreography are separate implementations.
