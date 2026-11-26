from pathlib import Path

import yaml

from langchain_core.documents import Document

def load_patterns():
    patterns_path = Path(__file__).with_name("patterns.yaml")

    with patterns_path.open("r", encoding="utf-8") as file:
        patterns = yaml.safe_load(file) # It reads YAML and converts it into normal Python objects.

    return patterns


def create_legal_documents(patterns):
    documents = []

    for pattern in patterns:

        content_parts = [
            f"Pattern: {pattern['name']}",
            f"Legal reference: {pattern['clause']}",
            f"Definition:\n{pattern['definition']}"
        ]

        if pattern["additional_provisions"]:
            provisions = "\n".join(pattern["additional_provisions"])
            content_parts.append(
                f"Additional provisions:\n{provisions}"
            )

        if pattern["illustrations"]:
            illustrations = "\n".join(pattern["illustrations"])
            content_parts.append(
                f"Official illustrations:\n{illustrations}"
            )

        page_content = "\n\n".join(content_parts)

        document = Document(
            page_content=page_content,
            metadata={
                "pattern_id": pattern["id"],
                "pattern_name": pattern["name"],
                "clause": pattern["clause"]
            }
        )

        documents.append(document)

    return documents


def load_canonical_documents():
    """Read the local legal corpus without initializing a retriever."""
    return create_legal_documents(load_patterns())


def create_vector_store(documents):
    from dotenv import load_dotenv
    from langchain_chroma import Chroma
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    from model_settings import EMBEDDING_MODEL

    load_dotenv()

    embeddings = GoogleGenerativeAIEmbeddings(
        model=EMBEDDING_MODEL
    )

    # Connect to the existing collection, or create it if needed.
    vector_store = Chroma(
        collection_name="dark_pattern_legal_knowledge",
        embedding_function=embeddings,
        persist_directory="./chroma_db"
    )

    # Get the documents already stored in Chroma.
    existing = vector_store.get(
        include=["documents", "metadatas"]
    )

    existing_documents = {
        doc_id: {
            "content": content,
            "metadata": metadata
        }
        for doc_id, content, metadata in zip(
            existing["ids"],
            existing["documents"],
            existing["metadatas"]
        )
    }

    new_documents = []
    new_ids = []
    updated_documents = []
    updated_ids = []

    for document in documents:
        doc_id = document.metadata["pattern_id"]

        if doc_id not in existing_documents:
            new_documents.append(document)
            new_ids.append(doc_id)

        elif (
            existing_documents[doc_id]["content"] != document.page_content
            or existing_documents[doc_id]["metadata"] != document.metadata
        ):
            updated_documents.append(document)
            updated_ids.append(doc_id)

    if new_documents:
        vector_store.add_documents(
            documents=new_documents,
            ids=new_ids
        )

    if updated_documents:
        vector_store.update_documents(
            ids=updated_ids,
            documents=updated_documents
        )

    print("New documents added:", len(new_documents))
    print("Existing documents updated:", len(updated_documents))
    print("Total documents in collection:", len(vector_store.get()["ids"]))

    return vector_store

def retrieve_relevant_patterns(vector_store, query, k=3):
    results = vector_store.similarity_search(
        query,
        k=k
    )

    return results


if __name__ == "__main__":
    patterns = load_patterns()
    documents = create_legal_documents(patterns)

    vector_store = create_vector_store(documents)

    query = "Add travel insurance for ₹199."

    results = retrieve_relevant_patterns(
        vector_store,
        query,
        k=3
    )

    for result in results:
        print("\nPattern:", result.metadata["pattern_name"])
        print("Clause:", result.metadata["clause"])
        print("Content:", result.page_content[:300])
