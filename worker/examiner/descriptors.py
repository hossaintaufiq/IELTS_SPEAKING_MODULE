"""IELTS Speaking Band Descriptors, from docs/Judgement/ielts-speaking-band-descriptors.pdf.

Pronunciation is left out: it cannot be judged from a transcript.
"""

CRITERIA = {
    "fluency_coherence": ("Fluency and coherence", {
        9: "Fluent with only very occasional repetition or self-correction. Any hesitation is used only to prepare the content of the "
           "next utterance, not to find words or grammar. Speech is situationally appropriate and cohesive features are fully "
           "acceptable. Topic development is fully coherent and appropriately extended.",
        8: "Fluent with only very occasional repetition or self-correction. Hesitation may occasionally be used to find words or "
           "grammar, but most will be content related. Topic development is coherent, appropriate and relevant.",
        7: "Able to keep going and readily produce long turns without noticeable effort. Some hesitation, repetition and/or "
           "self-correction may occur, often mid-sentence, indicating problems with accessing appropriate language, but these will "
           "not affect coherence. Flexible use of spoken discourse markers, connectives and cohesive features.",
        6: "Able to keep going and demonstrates a willingness to produce long turns. Coherence may be lost at times as a result of "
           "hesitation, repetition and/or self-correction. Uses a range of spoken discourse markers, connectives and cohesive "
           "features though not always appropriately.",
        5: "Usually able to keep going, but relies on repetition and self-correction to do so and/or on slow speech. Hesitations are "
           "often associated with mid-sentence searches for fairly basic words and grammar. Overuse of certain discourse markers, "
           "connectives and other cohesive features. More complex speech usually causes disfluency but simpler language may be "
           "produced fluently.",
        4: "Unable to keep going without noticeable pauses. Speech may be slow with frequent repetition. Often self-corrects. Can "
           "link simple sentences but often with repetitious use of connectives. Some breakdowns in coherence.",
        3: "Frequent, sometimes long, pauses while searching for words. Limited ability to link simple sentences and go beyond "
           "simple responses to questions. Frequently unable to convey the basic message.",
        2: "Lengthy pauses before nearly every word. Isolated words may be recognisable but speech is of virtually no communicative "
           "significance.",
        1: "Essentially none. Speech is totally incoherent.",
    }),
    "lexical_resource": ("Lexical resource", {
        9: "Total flexibility and precise use in all contexts. Sustained use of accurate and idiomatic language.",
        8: "Wide resource, readily and flexibly used to discuss all topics and convey precise meaning. Skilful use of less common "
           "and idiomatic items despite occasional inaccuracies in word choice and collocation. Effective use of paraphrase as "
           "required.",
        7: "Resource flexibly used to discuss a variety of topics. Some ability to use less common and idiomatic items and an "
           "awareness of style and collocation is evident, though inappropriacies occur. Effective use of paraphrase as required.",
        6: "Resource sufficient to discuss topics at length. Vocabulary use may be inappropriate but meaning is clear. Generally "
           "able to paraphrase successfully.",
        5: "Resource sufficient to discuss familiar and unfamiliar topics but there is limited flexibility. Attempts paraphrase but "
           "not always with success.",
        4: "Resource sufficient for familiar topics but only basic meaning can be conveyed on unfamiliar topics. Frequent "
           "inappropriacies and errors in word choice. Rarely attempts paraphrase.",
        3: "Resource limited to simple vocabulary used primarily to convey personal information. Vocabulary inadequate for "
           "unfamiliar topics.",
        2: "Very limited resource. Utterances consist of isolated words or memorised utterances. Little communication possible.",
        1: "No resource bar a few isolated words. No communication possible.",
    }),
    "grammar": ("Grammatical range and accuracy", {
        9: "Structures are precise and accurate at all times, apart from mistakes characteristic of native speaker speech.",
        8: "Wide range of structures, flexibly used. The majority of sentences are error free. Occasional inappropriacies and "
           "non-systematic errors occur. A few basic errors may persist.",
        7: "A range of structures flexibly used. Error-free sentences are frequent. Both simple and complex sentences are used "
           "effectively despite some errors. A few basic errors persist.",
        6: "Produces a mix of short and complex sentence forms and a variety of structures with limited flexibility. Though errors "
           "frequently occur in complex structures, these rarely impede communication.",
        5: "Basic sentence forms are fairly well controlled for accuracy. Complex structures are attempted but these are limited in "
           "range, nearly always contain errors and may lead to the need for reformulation.",
        4: "Can produce basic sentence forms and some short utterances are error-free. Subordinate clauses are rare and, overall, "
           "turns are short, structures are repetitive and errors are frequent.",
        3: "Basic sentence forms are attempted but grammatical errors are numerous except in apparently memorised utterances.",
        2: "No evidence of basic sentence forms.",
        1: "No rateable language unless memorised.",
    }),
}
