import {Component, type ReactNode} from "react";

/** One broken message (or panel) shows a short note instead of unmounting the whole app. */
export class ErrorBoundary extends Component<{children: ReactNode; what?: string}, {failed: boolean}> {
  state = {failed: false};
  static getDerivedStateFromError() { return {failed: true}; }
  componentDidCatch(err: unknown) { console.error("wonderflow render error:", err); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="m-err">This {this.props.what || "part"} could not be shown.{" "}
        <button className="pc-link" onClick={() => this.setState({failed: false})}>Try again</button>
      </div>
    );
  }
}
