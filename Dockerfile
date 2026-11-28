# Preserve the proven worker runtime and baked models. No runtime downloads.
FROM registry.runpod.net/itzing-upscale-interpolation-runpod-hub-main-dockerfile:76dfc466a
COPY handler.py upscale_controls.py upscale_contract.json /
COPY workflow/ /workflow/
COPY workflow/engui-vp9-webm.json /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/video_formats/engui-vp9-webm.json
RUN test -f /ComfyUI/custom_nodes/ComfyUI-VideoHelperSuite/video_formats/h265-mp4.json
RUN python3 -m py_compile /handler.py /upscale_controls.py
CMD ["/entrypoint.sh"]
