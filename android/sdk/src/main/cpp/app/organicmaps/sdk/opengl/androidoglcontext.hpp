#pragma once

#include <memory>
#include "drape/gl_includes.hpp"
#include "drape/oglcontext.hpp"
#include "presentation_state.hpp"

#include <atomic>

namespace android
{
class AndroidOGLContext : public dp::OGLContext
{
public:
  AndroidOGLContext(EGLDisplay display, EGLSurface surface, EGLConfig config, AndroidOGLContext * contextToShareWith,
                    std::shared_ptr<PresentationState> presentation = {});
  ~AndroidOGLContext();

  void MakeCurrent() override;
  void DoneCurrent() override;
  bool BeginRendering() override;
  void Present() override;
  void PresentEmpty() override;
  void SetFramebuffer(ref_ptr<dp::BaseFramebuffer> framebuffer) override;
  void SetRenderingEnabled(bool enabled) override;
  void SetPresentAvailable(bool available) override;
  bool IsPresentationSuspended() const override { return !m_presentAvailable || !m_surfaceValid; }
  bool Validate() override;

  void SetSurface(EGLSurface surface);
  void ResetSurface();

  void ClearCurrent();

private:
  void Swap(bool scene);

  // Render-thread snapshot, taken before drawing rather than after message processing.
  uint64_t m_frameGeneration = 0;

  // {@ Owned by Context
  EGLContext m_nativeContext;
  // @}

  // {@ Owned by Factory
  EGLSurface m_surface;
  EGLDisplay m_display;
  // @}

  std::shared_ptr<PresentationState> m_presentation;
  std::atomic<bool> m_presentAvailable;
  // A lost native surface is not made usable by an Activity resume. Only a
  // successful surface attachment can admit it again.
  std::atomic<bool> m_surfaceValid{true};
};
}  // namespace android
