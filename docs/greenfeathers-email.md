Subject: GFIP3 wired camera – please stop crippling the RTSP/ONVIF stream in firmware

Hello,

I have one of your 3rd-generation wired PoE bird box cameras (GFIP3), and I'm very happy with
it as a product – except for one deliberate limitation that I'd like to ask you to fix in
firmware.

The local RTSP/ONVIF video stream is locked to an extremely low H.264 encoder quality: quality
7 out of 100, roughly 650 kbit/s at 1920x1080. The picture is soft and grainy as a result,
especially under infrared at night. The feed in your own app looks far better, which proves the
hardware (an Anyka AK3918EV200) is perfectly capable of a much higher-quality encode – the
good quality is simply not made available to anything outside your app.

This matters because you advertise and document RTSP and ONVIF access, and provide guides for
viewing the camera in OBS, NVRs and similar. In practice, those integrations (including Home
Assistant / Frigate, which I use) only ever receive the crippled 650 kbit/s stream. I have
tried every supported route to raise it:

  - The app exposes no video-quality, bitrate, resolution or frame-rate setting at all for the
    GFIP3 (only an anti-flicker toggle).
  - ONVIF SetVideoEncoderConfiguration is accepted by the camera but silently ignored – the
    encoder quality does not change.
  - Your VMS "Encode Config" tool, which does expose these settings, does not support this
    generation of camera.

What makes this especially disappointing is that it's a regression: your older NCIP-series
cameras let users adjust quality, bitrate and CBR/VBR through VMS. The 3rd generation has
removed that, which looks a lot like deliberately locking customers into the app. For a
subscription-free camera marketed on its openness, hobbling every non-app use to 7/100 quality
is a poor trade.

I'd be grateful if you could pass this to your firmware team with a request to do any one of
the following:

  1. Expose video quality / bitrate / resolution settings for the GFIP3, either in the app or
     over ONVIF; or
  2. Make the camera honour ONVIF SetVideoEncoderConfiguration so standard tools can set them;
     or
  3. Simply raise the default main-stream encoder quality to a sensible level (e.g. a
     2–4 Mbit/s selectable bitrate), as the hardware clearly supports.

Any of these would make the camera genuinely usable for the local-recording and smart-home
setups your own documentation points customers towards.

Thank you for considering it.

Kind regards,
Mark Cheverton
