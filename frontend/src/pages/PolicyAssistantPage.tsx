import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { DemoNotice, EmptyState, ErrorMessage, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";
import { ApiError, api } from "../lib/api";
import type { PolicyChatResponse, PolicyPassage, PolicyQueryResponse } from "../types";

const suggestedQuestions = [
  "What is the maximum meal expense?",
  "Are receipts required for expenses?",
  "How soon should expenses be submitted?",
];

type ViewMode = "chat" | "evidence";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  passages?: PolicyPassage[];
  insufficientEvidence?: boolean;
}

function createMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function getChatErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "The policy assistant could not complete your request. Please try again.";
  }
  if (error.status === 401) {
    return "Your session has expired. Sign in again to continue.";
  }
  if (error.code === "TIMEOUT") {
    return "The policy assistant took too long to respond. Please try again.";
  }
  if (error.code === "NETWORK_ERROR") {
    return "The policy service could not be reached. Check your connection and try again.";
  }
  if (error.status === 504) {
    return "The policy assistant timed out while preparing a response. Please try again.";
  }
  if (error.status === 502 || error.status === 503) {
    return "The policy assistant is temporarily unavailable. Please try again shortly.";
  }
  if (error.status === 422) {
    return "That question could not be processed. Rephrase it and try again.";
  }
  return error.message || "The policy assistant could not complete your request.";
}

export function PolicyAssistantPage() {
  const [mode, setMode] = useState<ViewMode>("chat");

  return (
    <>
      <SectionHeading
        eyebrow="Policy guidance"
        title="Policy assistant"
        description={
          mode === "chat"
            ? "Ask questions in natural language and review the policy sources behind each response."
            : "Search policy evidence using the original TF-IDF retrieval."
        }
        action={
          <button
            type="button"
            className="button button-secondary policy-mode-button"
            onClick={() => setMode(mode === "chat" ? "evidence" : "chat")}
            aria-label={mode === "chat" ? "Switch to classic evidence search" : "Switch to AI policy chat"}
          >
            <Icon name={mode === "chat" ? "search" : "policy"} size={15} />
            {mode === "chat" ? "Classic evidence search" : "AI policy chat"}
          </button>
        }
      />
      <div className="policy-demo-notice">
        <DemoNotice compact />
        <p>
          Chatbot responses are informational only and are not final compliance decisions or
          approvals.
        </p>
      </div>

      {mode === "chat" ? <PolicyChat /> : <ClassicPolicySearch />}
    </>
  );
}

function PolicyChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retryQuestion, setRetryQuestion] = useState("");
  const requestInFlight = useRef(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, loading, error]);

  async function sendQuestion(rawQuestion: string, addUserMessage = true) {
    const trimmedQuestion = rawQuestion.trim();
    if (requestInFlight.current || trimmedQuestion.length < 3) {
      return;
    }

    requestInFlight.current = true;
    setLoading(true);
    setError("");
    setRetryQuestion("");
    if (addUserMessage) {
      setMessages((current) => [
        ...current,
        { id: createMessageId(), role: "user", content: trimmedQuestion },
      ]);
      setQuestion("");
    }

    try {
      const response: PolicyChatResponse = await api.chatPolicy({ question: trimmedQuestion });
      if (!response.is_demo_policy) {
        throw new ApiError(
          "The response did not identify its source as fictional demonstration data. It was not displayed.",
          502,
        );
      }
      if (!response.answer.trim()) {
        throw new ApiError("The assistant returned an empty response. Please try again.", 502);
      }
      if (!response.insufficient_evidence && response.passages.length === 0) {
        throw new ApiError(
          "The response did not include supporting policy references. It was not displayed.",
          502,
        );
      }

      setMessages((current) => [
        ...current,
        {
          id: createMessageId(),
          role: "assistant",
          content: response.answer,
          passages: response.passages,
          insufficientEvidence: response.insufficient_evidence,
        },
      ]);
    } catch (caught) {
      setError(getChatErrorMessage(caught));
      setRetryQuestion(trimmedQuestion);
    } finally {
      requestInFlight.current = false;
      setLoading(false);
      inputRef.current?.focus();
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendQuestion(question);
  }

  function handleInputKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  return (
    <section className="policy-chat-panel" aria-label="Policy assistant chat">
      <header className="policy-chat-header">
        <div className="policy-chat-heading">
          <span className="policy-chat-avatar"><Icon name="policy" size={19} /></span>
          <div>
            <h2>Ask about the expense policy</h2>
            <p>Answers are grounded in retrieved policy passages.</p>
          </div>
        </div>
        <span className="policy-chat-method">Semantic search</span>
      </header>

      <div className="policy-chat-thread" role="log" aria-live="polite" aria-relevant="additions text">
        {messages.length === 0 && (
          <div className="policy-chat-welcome">
            <span className="policy-chat-welcome-icon"><Icon name="policy" size={24} /></span>
            <h3>How can I help with the policy?</h3>
            <p>Ask a question or choose an example to get started.</p>
            <div className="policy-chat-suggestions" aria-label="Example policy questions">
              {suggestedQuestions.map((suggestion) => (
                <button
                  type="button"
                  key={suggestion}
                  onClick={() => void sendQuestion(suggestion)}
                  disabled={loading}
                >
                  {suggestion}
                  <Icon name="arrow" size={14} />
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message) => (
          <article
            className={`policy-chat-message policy-chat-message-${message.role}`}
            key={message.id}
          >
            <span className={`policy-message-avatar policy-message-avatar-${message.role}`}>
              {message.role === "assistant" ? <Icon name="policy" size={15} /> : "You"}
            </span>
            <div className="policy-message-content">
              {message.role === "assistant" && message.insufficientEvidence && (
                <div className="policy-insufficient-label">
                  <Icon name="shield" size={14} />
                  Insufficient policy evidence
                </div>
              )}
              <div className="policy-message-bubble">{message.content}</div>
              {message.role === "assistant" && message.passages && message.passages.length > 0 && (
                <CitationReferences passages={message.passages} />
              )}
            </div>
          </article>
        ))}

        {loading && (
          <div className="policy-chat-message policy-chat-message-assistant" role="status">
            <span className="policy-message-avatar policy-message-avatar-assistant">
              <Icon name="policy" size={15} />
            </span>
            <div className="policy-message-content">
              <div className="policy-message-bubble policy-typing-indicator">
                <span />
                <span />
                <span />
                <span className="sr-only">Searching policy sources and preparing a response</span>
              </div>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {error && (
        <div className="policy-chat-error">
          <ErrorMessage
            title="Unable to get a policy response"
            message={error}
            action={
              retryQuestion ? (
                <button
                  type="button"
                  className="button button-secondary"
                  onClick={() => void sendQuestion(retryQuestion, false)}
                  disabled={loading}
                >
                  <Icon name="refresh" size={14} />
                  Try again
                </button>
              ) : undefined
            }
          />
        </div>
      )}

      <form className="policy-chat-composer" onSubmit={submit}>
        <label className="sr-only" htmlFor="policy-chat-question">Ask a policy question</label>
        <textarea
          ref={inputRef}
          id="policy-chat-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={handleInputKeyDown}
          placeholder="Ask a question about the expense policy…"
          maxLength={500}
          rows={2}
          disabled={loading}
          aria-describedby="policy-chat-hint"
        />
        <button
          type="submit"
          className="button button-primary policy-chat-send"
          disabled={loading || question.trim().length < 3}
          aria-label="Send policy question"
        >
          <span>{loading ? "Sending…" : "Send"}</span>
          <Icon name="arrow" size={16} />
        </button>
        <div className="policy-chat-composer-hint" id="policy-chat-hint">
          <span>Enter to send · Shift+Enter for a new line</span>
          <span>{question.length}/500</span>
        </div>
      </form>
    </section>
  );
}

function CitationReferences({ passages }: { passages: PolicyPassage[] }) {
  return (
    <div className="policy-chat-citations">
      <h3>
        <Icon name="file" size={14} />
        Policy references ({passages.length})
      </h3>
      <div className="policy-chat-citation-list">
        {passages.map((passage, index) => (
          <details className="policy-chat-citation" key={`${passage.citation}-${index}`}>
            <summary>
              <span className="section-chip">{passage.section_id}</span>
              <span className="policy-citation-summary-content">
                <span className="policy-citation-title">{passage.section_title}</span>
                <span className="policy-citation-summary-meta">
                  {passage.source_document} · Version {passage.version} · Page {passage.page}
                </span>
              </span>
              <Icon name="chevron" size={14} />
            </summary>
            <div className="policy-citation-details">
              <p className="policy-citation-meta">
                <span>{passage.source_document}</span>
                <span>Version {passage.version}</span>
                <span>Page {passage.page}</span>
              </p>
              <blockquote>{passage.text}</blockquote>
              <p className="policy-citation-source">{passage.citation}</p>
            </div>
          </details>
        ))}
      </div>
    </div>
  );
}

function ClassicPolicySearch() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<PolicyQueryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedQuestion = question.trim();
    if (trimmedQuestion.length < 3) {
      setError("Enter a policy question with at least three characters.");
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      setResult(await api.queryPolicy(trimmedQuestion));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The policy query could not be completed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <section className="policy-search-panel">
        <div className="policy-search-heading">
          <div className="policy-search-icon"><Icon name="search" size={21} /></div>
          <div>
            <h2>Search policy evidence</h2>
            <p>Retrieve source passages using the original TF-IDF search.</p>
          </div>
        </div>
        <form className="policy-search-form" onSubmit={submit}>
          <label className="sr-only" htmlFor="policy-question">Policy question</label>
          <input
            id="policy-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="e.g. What is the maximum meal expense?"
            maxLength={500}
            minLength={3}
            required
          />
          <button type="submit" className="button button-primary" disabled={loading}>
            <Icon name="search" size={16} />
            {loading ? "Searching…" : "Search policy"}
          </button>
        </form>
        <div className="suggested-questions">
          <span>Try asking</span>
          {suggestedQuestions.map((suggestion) => (
            <button type="button" key={suggestion} onClick={() => setQuestion(suggestion)}>
              {suggestion}
            </button>
          ))}
        </div>
      </section>

      {error && <ErrorMessage title="Policy query unavailable" message={error} />}
      {loading && (
        <div className="policy-search-loading" role="status">Searching the demonstration policy…</div>
      )}
      {result && (
        <section className="policy-results">
          <div className="policy-results-header">
            <div>
              <div className="eyebrow">Retrieved response</div>
              <h2>Evidence for your question</h2>
            </div>
            <span className="retrieval-method">TF-IDF · cosine similarity</span>
          </div>
          {!result.is_demo_policy ? (
            <ErrorMessage
              title="Policy source could not be verified"
              message="The API response did not identify this as fictional demonstration data. Its answer and citations are not displayed."
            />
          ) : result.insufficient_evidence ? (
            <div className="insufficient-evidence">
              <span className="insufficient-icon"><Icon name="shield" size={18} /></span>
              <div>
                <strong>Insufficient policy evidence</strong>
                <p>{result.answer}</p>
                <small>No rule or citation has been inferred.</small>
              </div>
            </div>
          ) : (
            <>
              <article className="policy-answer-card">
                <span className="answer-label">Short answer</span>
                <p>{result.answer}</p>
              </article>
              <div className="passage-heading">
                <div>
                  <h3>Relevant passages</h3>
                  <p>{result.passages.length} source passage{result.passages.length === 1 ? "" : "s"}</p>
                </div>
              </div>
              <div className="passage-list">
                {result.passages.map((passage, index) => (
                  <article className="passage-card" key={`${passage.section_id}-${index}`}>
                    <div className="passage-topline">
                      <span className="section-chip">{passage.section_id}</span>
                      <span className="relevance-score">
                        Relevance {(passage.relevance_score * 100).toFixed(1)}%
                      </span>
                    </div>
                    <h4>{passage.section_title}</h4>
                    <blockquote>{passage.text}</blockquote>
                    <div className="citation-line">
                      <Icon name="file" size={15} />
                      <span>{passage.citation}</span>
                    </div>
                  </article>
                ))}
              </div>
            </>
          )}
        </section>
      )}
      {!loading && !result && !error && (
        <div className="policy-empty">
          <EmptyState
            icon="policy"
            title="Search with the original retriever"
            description="This view preserves the existing TF-IDF and cosine-similarity evidence search."
          />
        </div>
      )}
    </>
  );
}
