import { useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";
import { DemoNotice, EmptyState, ErrorMessage, LoadingState, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";
import type { PolicyQueryResponse } from "../types";

const suggestedQuestions = [
  "What is the maximum meal expense?",
  "Are receipts required for expenses?",
  "How soon should expenses be submitted?",
];

export function PolicyAssistantPage() {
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
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The policy query could not be completed.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <SectionHeading
        eyebrow="Cited evidence"
        title="Policy assistant"
        description="Ask a question and inspect the retrieved passages and source metadata."
      />
      <DemoNotice />

      <section className="policy-search-panel">
        <div className="policy-search-heading">
          <div className="policy-search-icon"><Icon name="search" size={21} /></div>
          <div>
            <h2>What would you like to know?</h2>
            <p>Answers repeat retrieved text; unsupported questions return insufficient evidence.</p>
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
            <button
              type="button"
              key={suggestion}
              onClick={() => setQuestion(suggestion)}
            >
              {suggestion}
            </button>
          ))}
        </div>
      </section>

      {error && <ErrorMessage title="Policy query unavailable" message={error} />}
      {loading && <LoadingState label="Searching the demonstration policy…" />}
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
            title="Citations stay attached to the answer"
            description="The retriever uses local TF-IDF and cosine similarity. It does not use embeddings or an LLM."
          />
        </div>
      )}
    </>
  );
}
